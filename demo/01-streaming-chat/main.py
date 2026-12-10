import os
from fastapi import FastAPI
from fastapi.responses import StreamingResponse
from langchain_deepseek import ChatDeepSeek
from pydantic import BaseModel

import json

app = FastAPI()

model = ChatDeepSeek(
    model="deepseek-flash",
    api_key=os.environ["DASHSCOPE_API_KEY"],
    extra_body={'thinking':{"type":"disabled"}}
)

class ChatRequest(BaseModel):
    message:str

async def generate(message: str):
    try:
        async for chunk in model.astream(message):
            if chunk.text:
                data = json.dumps(
                    {"text": chunk.text},
                    ensure_ascii=False,
                )
                yield f"data: {data}\n\n"

    except Exception:
        yield 'event: error\ndata: {"message":"模型调用失败，请重试"}\n\n'
        return

    yield "event: done\ndata: {}\n\n"

@app.post("/chat")
async def chat(body:ChatRequest):
    return StreamingResponse(
        generate(body.message),
        media_type="text/event-stream"
    )
