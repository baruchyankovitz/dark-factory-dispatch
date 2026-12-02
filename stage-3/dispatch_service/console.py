"""GET /console: the operations page, served from console.html (nothing loaded from elsewhere)."""
import os

from starlette.responses import HTMLResponse

_PAGE = open(os.path.join(os.path.dirname(__file__), "console.html"), encoding="utf-8").read()


async def page(request):
    return HTMLResponse(_PAGE, headers={"Cache-Control": "no-store"})
