"""算命平台 — FastAPI 主程序（DeepSeek / OpenAI 兼容）"""
import json
import os
from datetime import datetime

from dotenv import load_dotenv
load_dotenv()

import openai
from fastapi import FastAPI, Request, Form, HTTPException
from fastapi.responses import StreamingResponse, HTMLResponse, RedirectResponse
from fastapi.staticfiles import StaticFiles
from jinja2 import Environment, FileSystemLoader
from sqlalchemy import select

from database import init_db, async_session
from models import FortuneRecord
from prompt import SYSTEM_PROMPT, build_user_message

# ── 环境变量 ─────────────────────────────────────────────
API_KEY = os.getenv("API_KEY", "")
API_BASE_URL = os.getenv("API_BASE_URL", "https://api.deepseek.com")
API_MODEL = os.getenv("API_MODEL", "deepseek-chat")

# ── 时辰换算表 ───────────────────────────────────────────
HOUR_TO_SHICHEN = {
    0: "子", 1: "丑", 2: "丑", 3: "寅", 4: "寅", 5: "卯", 6: "卯",
    7: "辰", 8: "辰", 9: "巳", 10: "巳", 11: "午", 12: "午",
    13: "未", 14: "未", 15: "申", 16: "申", 17: "酉", 18: "酉",
    19: "戌", 20: "戌", 21: "亥", 22: "亥", 23: "子",
}

# ── FastAPI 初始化 ───────────────────────────────────────
from contextlib import asynccontextmanager

BASE_DIR = os.path.dirname(os.path.abspath(__file__))
jinja_env = Environment(loader=FileSystemLoader(os.path.join(BASE_DIR, "templates")))


def render_template(name: str, context: dict) -> HTMLResponse:
    template = jinja_env.get_template(name)
    return HTMLResponse(template.render(**context))


@asynccontextmanager
async def lifespan(app: FastAPI):
    await init_db()
    yield


app = FastAPI(title="传统子平术命理分析", version="1.0.0", lifespan=lifespan)
app.mount("/static", StaticFiles(directory=os.path.join(BASE_DIR, "static")), name="static")


def hour_to_shichen(hour: int) -> str:
    """将小时转换为十二时辰"""
    return HOUR_TO_SHICHEN.get(hour, "子")


# ── 路由 ─────────────────────────────────────────────────

@app.get("/", response_class=HTMLResponse)
async def index(request: Request):
    """首页 — 算命表单"""
    return render_template("index.html", {"request": request})


@app.post("/calculate")
async def calculate(
    request: Request,
    gender: str = Form(...),
    birth_date: str = Form(...),
    birth_time: str = Form(...),
    birthplace: str = Form(...),
    focus_area: str = Form("综合"),
):
    """SSE 流式算命"""
    if not API_KEY:
        async def error_stream():
            yield f"data: {json.dumps({'type': 'error', 'content': '请先配置 API_KEY 环境变量（DeepSeek 或其他 OpenAI 兼容 API Key）'})}\n\n"
        return StreamingResponse(error_stream(), media_type="text/event-stream")

    # 自动换算时辰
    try:
        hour = int(birth_time.split(":")[0])
    except (ValueError, IndexError):
        hour = 0
    birth_hour_cn = hour_to_shichen(hour)

    user_message = build_user_message(
        gender=gender,
        birth_date=birth_date,
        birth_time=birth_time,
        birth_hour_cn=birth_hour_cn,
        birthplace=birthplace,
        focus_area=focus_area,
    )

    client = openai.AsyncOpenAI(
        api_key=API_KEY,
        base_url=API_BASE_URL,
    )

    async def generate():
        full_result = ""
        record_id = ""
        try:
            stream = await client.chat.completions.create(
                model=API_MODEL,
                max_tokens=8192,
                temperature=0.7,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": user_message},
                ],
                stream=True,
            )

            async for chunk in stream:
                if chunk.choices and chunk.choices[0].delta.content:
                    text = chunk.choices[0].delta.content
                    full_result += text
                    yield f"data: {json.dumps({'type': 'chunk', 'content': text})}\n\n"

            # 流式完成后保存数据库
            record = FortuneRecord(
                gender=gender,
                birth_date=datetime.strptime(birth_date, "%Y-%m-%d").date(),
                birth_time=birth_time,
                birth_hour_cn=birth_hour_cn,
                birthplace=birthplace,
                focus_area=focus_area,
                result=full_result,
            )
            async with async_session() as db:
                db.add(record)
                await db.commit()
                await db.refresh(record)
                record_id = record.id

            yield f"data: {json.dumps({'type': 'done', 'id': record_id})}\n\n"

        except openai.APIError as e:
            yield f"data: {json.dumps({'type': 'error', 'content': f'API 调用失败: {str(e)}'})}\n\n"
        except Exception as e:
            yield f"data: {json.dumps({'type': 'error', 'content': f'系统错误: {str(e)}'})}\n\n"

    return StreamingResponse(generate(), media_type="text/event-stream")


@app.get("/history", response_class=HTMLResponse)
async def history(request: Request):
    """历史记录列表"""
    async with async_session() as db:
        result = await db.execute(
            select(FortuneRecord).order_by(FortuneRecord.created_at.desc()).limit(50)
        )
        records = result.scalars().all()
    return render_template("history.html", {"request": request, "records": records})


@app.get("/history/{record_id}", response_class=HTMLResponse)
async def view_record(request: Request, record_id: str):
    """查看单条算命记录"""
    async with async_session() as db:
        result = await db.execute(
            select(FortuneRecord).where(FortuneRecord.id == record_id)
        )
        record = result.scalar_one_or_none()
    if record is None:
        raise HTTPException(status_code=404, detail="记录不存在")
    return render_template("result_page.html", {"request": request, "record": record})


@app.post("/history/{record_id}/delete")
async def delete_record(record_id: str):
    """删除算命记录"""
    async with async_session() as db:
        result = await db.execute(
            select(FortuneRecord).where(FortuneRecord.id == record_id)
        )
        record = result.scalar_one_or_none()
        if record is None:
            raise HTTPException(status_code=404, detail="记录不存在")
        await db.delete(record)
        await db.commit()
    return RedirectResponse("/history", status_code=303)


# ── 启动入口 ─────────────────────────────────────────────
if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
