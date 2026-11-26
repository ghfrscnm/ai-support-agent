from fastapi import FastAPI

app = FastAPI(title="AI Support Agent")

@app.get("/")
def root():
    return {"status": "ok", "service": "ai-support-agent"}

@app.get("/health")
def health():
    return {"status": "healthy"}
