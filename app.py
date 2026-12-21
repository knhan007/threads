import asyncio
import json
import os
import queue
import threading
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path
from typing import List, Optional

from fastapi import FastAPI, Request
from fastapi.middleware.gzip import GZipMiddleware
from fastapi.responses import FileResponse, JSONResponse, StreamingResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, Field

from checker_core import (
    CookieNormalizer,
    HAS_CURL_CFFI,
    HAS_STD_REQUESTS,
    ThreadsCheckerEngine,
    run_self_tests,
)

BASE_DIR = Path(__file__).resolve().parent
STATIC_DIR = BASE_DIR / "static"

app = FastAPI(title="Threads Comment Checker Pro", docs_url=None, redoc_url=None)
app.add_middleware(GZipMiddleware, minimum_size=1024)

if STATIC_DIR.exists():
    app.mount("/static", StaticFiles(directory=str(STATIC_DIR)), name="static")


class LinkTask(BaseModel):
    idx: int
    url: str


class CheckStreamRequest(BaseModel):
    links: List[LinkTask] = Field(default_factory=list, max_length=25000)
    max_hours: float = Field(default=24.0, gt=0, le=8760)
    workers: int = Field(default=10, ge=1, le=25)
    block_foreign: bool = True
    turbo_mode: bool = True
    cookies: List[str] = Field(default_factory=list, max_length=50)


class TestCookieRequest(BaseModel):
    cookie: str = ""


def _build_server_cookie_pool(client_cookies: List[str]) -> List[str]:
    pool: List[str] = []
    for raw in client_cookies:
        cleaned = CookieNormalizer.normalize(raw)
        if cleaned and cleaned not in pool:
            pool.append(cleaned)

    # Tùy chọn: biến môi trường DEFAULT_THREADS_COOKIE trên Railway (phân tách bằng || hoặc xuống dòng)
    env_cookie = os.getenv("DEFAULT_THREADS_COOKIE", "").strip()
    if not pool and env_cookie:
        for part in env_cookie.replace("||", "\n").splitlines():
            cleaned = CookieNormalizer.normalize(part)
            if cleaned and cleaned not in pool:
                pool.append(cleaned)
    return pool


@app.get("/")
async def index():
    index_file = STATIC_DIR / "index.html"
    if not index_file.exists():
        return JSONResponse({"error": "Missing static/index.html"}, status_code=500)
    return FileResponse(str(index_file), headers={"Cache-Control": "no-cache"})


@app.get("/api/health")
async def health():
    return {
        "status": "ok",
        "curl_cffi": HAS_CURL_CFFI,
        "requests": HAS_STD_REQUESTS,
        "has_env_cookie": bool(os.getenv("DEFAULT_THREADS_COOKIE", "").strip()),
    }


@app.post("/api/test-cookie")
async def test_cookie(payload: TestCookieRequest):
    engine = ThreadsCheckerEngine()
    loop = asyncio.get_running_loop()
    ok, msg = await loop.run_in_executor(None, engine.test_cookie_health, payload.cookie)
    uid = CookieNormalizer.extract_uid(CookieNormalizer.normalize(payload.cookie))
    return {"ok": ok, "message": msg, "uid": uid}


@app.get("/api/self-test")
async def self_test():
    loop = asyncio.get_running_loop()
    passed, summary, details = await loop.run_in_executor(None, run_self_tests)
    return {"passed": passed, "summary": summary, "details": details}


@app.post("/api/check-stream")
async def check_stream(request: Request, payload: CheckStreamRequest):
    tasks = [(item.idx, item.url.strip()) for item in payload.links if item.url.strip()]
    if not tasks:
        return JSONResponse({"error": "Danh sách link trống"}, status_code=400)

    cookie_pool = _build_server_cookie_pool(payload.cookies)
    stop_event = threading.Event()
    engine = ThreadsCheckerEngine(stop_event=stop_event)
    engine.reset_for_run(cookie_pool, clear_caches=True)
    result_queue: "queue.Queue" = queue.Queue()

    total = len(tasks)
    workers = max(1, min(payload.workers, 25, total))

    def _run_batch():
        completed = 0
        executor = ThreadPoolExecutor(max_workers=workers)
        try:
            futures = {
                executor.submit(
                    engine.check_single_url,
                    idx,
                    url,
                    payload.max_hours,
                    payload.block_foreign,
                    payload.turbo_mode,
                ): (idx, url)
                for idx, url in tasks
            }
            for future in as_completed(futures):
                if stop_event.is_set():
                    break
                idx, url = futures[future]
                try:
                    res = future.result()
                except Exception as exc:
                    res = ThreadsCheckerEngine._make_dead_result(
                        idx, url, url, f"Lỗi nội bộ ({type(exc).__name__})"
                    )
                if res:
                    completed += 1
                    result_queue.put((res, completed))
        finally:
            executor.shutdown(wait=False, cancel_futures=True)
            engine.close_all_sessions()
            result_queue.put((None, completed))

    threading.Thread(target=_run_batch, daemon=True).start()

    async def event_generator():
        start_meta = json.dumps({"type": "start", "total": total, "cookies": len(cookie_pool)}, ensure_ascii=False)
        yield f"data: {start_meta}\n\n"

        last_ping = time.monotonic()
        done = False
        try:
            while not done:
                if await request.is_disconnected():
                    stop_event.set()
                    break

                batch = []
                completed_now = 0
                for _ in range(80):
                    try:
                        res, comp = result_queue.get_nowait()
                    except queue.Empty:
                        break
                    if res is None:
                        completed_now = comp
                        done = True
                        break
                    completed_now = comp
                    batch.append(res)

                if batch:
                    msg = json.dumps(
                        {"type": "batch", "items": batch, "completed": completed_now, "total": total},
                        ensure_ascii=False,
                    )
                    yield f"data: {msg}\n\n"
                    last_ping = time.monotonic()

                if done:
                    end_msg = json.dumps(
                        {"type": "done", "completed": completed_now, "total": total},
                        ensure_ascii=False,
                    )
                    yield f"data: {end_msg}\n\n"
                    break

                if (time.monotonic() - last_ping) > 10.0:
                    yield ": ping\n\n"
                    last_ping = time.monotonic()

                await asyncio.sleep(0.05)
        finally:
            stop_event.set()

    return StreamingResponse(
        event_generator(),
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache, no-transform",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )
