"""
HTTP front door for the sandbox: POST /execute {language, code, timeout_s}.
Each request boots an isolated microVM, runs the code, and tears it down.
Run with: sudo python3 server.py   (root/kvm-group needed for /dev/kvm)
"""
import asyncio
import json
from pathlib import Path

from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

import vm_manager

app = FastAPI(title="firecracker-sandbox")

LANGUAGES = json.loads(
    (Path(__file__).resolve().parent.parent / "configs" / "languages.json").read_text()
)


class ExecuteRequest(BaseModel):
    language: str
    code: str
    timeout_s: int = 10


@app.get("/health")
async def health():
    return {"status": "ok", "languages": list(LANGUAGES.keys())}


@app.post("/execute")
async def execute(req: ExecuteRequest):
    if req.language.lower() not in LANGUAGES:
        raise HTTPException(400, f"unsupported language '{req.language}'. "
                                  f"supported: {list(LANGUAGES.keys())}")
    if req.timeout_s > 30:
        raise HTTPException(400, "timeout_s capped at 30")

    try:
        # vm_manager is blocking (subprocess/socket calls) -> run off the event loop
        result = await asyncio.to_thread(
            vm_manager.execute, req.language.lower(), req.code, req.timeout_s
        )
    except vm_manager.MicroVMError as e:
        raise HTTPException(500, f"sandbox error: {e}")

    return result


if __name__ == "__main__":
    import uvicorn
    uvicorn.run(app, host="0.0.0.0", port=8000)
