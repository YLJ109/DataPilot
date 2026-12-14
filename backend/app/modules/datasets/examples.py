"""当前账户的可重复合成体验资料；不创建模型任务或示例报告。"""

import asyncio
import csv
import hashlib
from decimal import Decimal
from io import BytesIO, StringIO

from sqlalchemy import select, text

from app.core.exception_handlers import ApiError
from app.modules.artifacts.models import Artifact
from app.modules.artifacts.service import (
    discard_unregistered_upload,
    get_file_source,
    register_file,
    store_upload,
)
from app.modules.datasets.models import Dataset, DatasetVersion
from app.modules.datasets.parser import inspect_csv


def _csv(columns, rows):
    buffer = StringIO(newline="")
    writer = csv.writer(buffer)
    writer.writerow(columns)
    writer.writerows(rows)
    return buffer.getvalue().encode("utf-8-sig")


def _matches_file(path, raw):
    try:
        with path.open("rb") as source:
            return source.read(len(raw) + 1) == raw
    except OSError:
        return False


def example_files():
    orders, refunds, operations = [], [], []
    products = [
        ("P001", "办公椅", "办公家具", 360, 220),
        ("P002", "台灯", "办公用品", 120, 65),
        ("P003", "显示器", "电子设备", 1200, 880),
    ]
    for month in range(1, 13):
        revenue = Decimal(0)
        for region_index, region in enumerate(("华东", "华南", "华北")):
            for product_index, (sku, name, _, price, cost) in enumerate(products):
                for batch in range(2):
                    number = len(orders) + 1
                    quantity = 8 + month + region_index * 2 + batch
                    if region == "华东" and month >= 7:
                        quantity = max(3, quantity - (month - 6) * 2)
                    if number == 181:
                        quantity = 100  # 明确可核查的大额候选，不标成真实业务异常。
                    amount = Decimal(price * quantity).quantize(Decimal("0.01"))
                    revenue += amount
                    identifier = f"EX2026{number:04d}"
                    day = 3 + region_index * 7 + product_index * 2 + batch
                    order_date = f"2026-{month:02d}-{day:02d}"
                    orders.append(
                        [
                            identifier,
                            order_date,
                            region,
                            sku,
                            name,
                            quantity,
                            str(amount),
                            f"{cost * quantity:.2f}",
                            ""
                            if number % 23 == 0
                            else f"示例客户{number % 17 + 1:02d}",
                        ]
                    )
                    if number % 17 == 0:
                        refunds.append(
                            [
                                identifier,
                                order_date,
                                str(
                                    (amount * Decimal("0.1")).quantize(Decimal("0.01"))
                                ),
                                "合成退货",
                            ]
                        )
        operations.append(
            [
                f"2026-{month:02d}-01",
                10000 + month * 800,
                200 + month * 15,
                18,
                str(revenue),
                f"{3500 + month * 200:.2f}",
            ]
        )
    return [
        (
            "orders",
            "示例·2026销售订单（合成）",
            "sample-orders-2026-v1.csv",
            "216笔合成订单，可测试季度对比、地区差异、缺失值和大额记录。",
            _csv(
                [
                    "订单号",
                    "订单日期",
                    "地区",
                    "商品编号",
                    "商品名称",
                    "销量",
                    "销售额",
                    "成本",
                    "客户名称",
                ],
                orders,
            ),
        ),
        (
            "refunds",
            "示例·2026退款记录（合成）",
            "sample-refunds-2026-v1.csv",
            "按订单号关联销售订单，测试退款汇总与净销售额；金额为人民币。",
            _csv(["订单号", "退款日期", "退款额", "原因"], refunds),
        ),
        (
            "products",
            "示例·商品资料（合成）",
            "sample-products-2026-v1.csv",
            "按商品编号与销售订单关联，补充商品类别；查找关联键唯一。",
            _csv(["商品编号", "商品名称", "商品类别", "单价", "单位成本"], products),
        ),
        (
            "operations",
            "示例·2026月度经营指标（合成）",
            "sample-operations-2026-v1.csv",
            "连续12个月，可测试统计、营销费用相关性和未来3个月收入预测。",
            _csv(
                ["月份", "访问量", "新增客户", "订单数", "收入", "营销费用"], operations
            ),
        ),
    ]


async def load_examples(session, owner_id, settings):
    stored_files = []
    completed = False
    records = {}
    try:
        async with session.begin():
            await session.execute(
                text("SELECT pg_advisory_xact_lock(hashtextextended(:key, 0))"),
                {"key": f"dataset-examples:{owner_id}"},
            )
            for key, name, filename, purpose, raw in example_files():
                digest = hashlib.sha256(raw).hexdigest()
                existing = (
                    await session.execute(
                        select(Dataset, DatasetVersion)
                        .join(DatasetVersion, DatasetVersion.dataset_id == Dataset.id)
                        .join(Artifact, DatasetVersion.artifact_id == Artifact.id)
                        .where(
                            Dataset.owner_id == owner_id,
                            Artifact.owner_id == owner_id,
                            Dataset.name == name,
                            Artifact.original_name == filename,
                            Artifact.sha256 == digest,
                            DatasetVersion.status == "ready",
                        )
                        .order_by(Dataset.created_at, DatasetVersion.version_no)
                        .limit(1)
                    )
                ).first()
                if existing:
                    dataset, version = existing
                    source = await get_file_source(
                        session, owner_id, version.artifact_id, settings.storage_dir
                    )
                    if not await asyncio.to_thread(_matches_file, source.path, raw):
                        raise ApiError(
                            409,
                            "example_file_unavailable",
                            "示例文件缺失或损坏，暂时无法使用。请在数据管理核对文件。",
                        )
                else:
                    stored = await asyncio.to_thread(
                        store_upload,
                        BytesIO(raw),
                        filename,
                        settings.storage_dir,
                        settings.upload_max_bytes,
                    )
                    stored_files.append(stored)
                    profile = await asyncio.to_thread(
                        inspect_csv, settings.storage_dir / stored.storage_key
                    )
                    artifact_id = await register_file(session, owner_id, stored)
                    dataset = Dataset(owner_id=owner_id, name=name)
                    session.add(dataset)
                    await session.flush()
                    version = DatasetVersion(
                        dataset_id=dataset.id,
                        artifact_id=artifact_id,
                        version_no=1,
                        status="ready",
                        profile=profile,
                    )
                    session.add(version)
                    await session.flush()
                records[key] = {
                    "id": str(dataset.id),
                    "name": dataset.name,
                    "version_id": str(version.id),
                    "status": "ready",
                    "purpose": purpose,
                    "row_count": version.profile["row_count"],
                }
        completed = True
    finally:
        if not completed:
            for stored in stored_files:
                await asyncio.shield(
                    discard_unregistered_upload(
                        session.bind, owner_id, stored, settings.storage_dir
                    )
                )

    def question(key, title, content, related=()):
        item = records[key]
        return {
            "question": content,
            "title": title,
            "dataset_id": item["id"],
            "version_id": item["version_id"],
            "related_inputs": [
                {
                    "dataset_id": records[key]["id"],
                    "version_id": records[key]["version_id"],
                }
                for key in related
            ],
        }

    return {
        "datasets": list(records.values()),
        "primary_dataset_id": records["orders"]["id"],
        "primary_version_id": records["orders"]["version_id"],
        "questions": [
            question(
                "orders",
                "哪个地区的销售额变化最大？",
                "按订单日期对比2026年第二季度和第三季度各地区销售额，找出变化最大的地区。销售额使用销售额字段，人民币，不扣退款。",
            ),
            question(
                "orders",
                "数据里有哪些空值？",
                "检查销售订单中客户名称的缺失情况，并汇总销售额的分布。",
            ),
            question(
                "orders",
                "哪些订单金额需要核查？",
                "用IQR方法查找销售额中的大额异常候选，列出需要核查的记录，不直接判断为错误。",
            ),
            question(
                "operations",
                "营销投入与收入有关吗？",
                "分析2026年月度经营指标中营销费用与收入的Pearson相关性，说明样本量和局限。",
            ),
            question(
                "operations",
                "未来三个月收入趋势如何？",
                "按月份汇总收入，用线性趋势预测未来3个月，展示留出误差和基线，不保证预测准确。",
            ),
            question(
                "orders",
                "扣除退款后，销售额变化多少？",
                "按订单号关联退款表，按订单日期比较2026年第二季度与第三季度净销售额。净销售额=销售额减退款额，币种人民币，退款按订单日期归属，未退款订单退款为0。",
                ("refunds",),
            ),
        ],
    }
