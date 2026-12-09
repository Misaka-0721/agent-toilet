import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run("agenttoilet.server:app", host=os.getenv("BIND_HOST", "127.0.0.1"),
                port=int(os.getenv("PORT", "8000")), workers=1, access_log=False)
