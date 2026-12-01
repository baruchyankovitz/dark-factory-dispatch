import os

import uvicorn

if __name__ == "__main__":
    uvicorn.run("dispatch_service.app:create", factory=True, host="0.0.0.0",
                port=int(os.environ.get("PORT", "8080")), workers=1, log_level="warning",
                access_log=False)
