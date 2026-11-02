from fastapi import FastAPI

app = FastAPI(title="Package Tracking MVP")


@app.get("/api/health")
def health():
    return {"status": "ok"}
