import os
import subprocess
import logging

logger = logging.getLogger(__name__)

def open_application(app_name: str) -> str:
    try:
        result = subprocess.run(["open", "-a", app_name], capture_output=True, text=True)
        if result.returncode == 0:
            return f"Successfully opened {app_name}."
        return f"Could not find or open application {app_name}."
    except Exception as e:
        return f"Error opening application: {e}"

def open_file_or_folder(path: str) -> str:
    expanded_path = os.path.expanduser(path)
    if not os.path.exists(expanded_path):
        desktop_alt = os.path.expanduser(f"~/Desktop/{path}")
        if os.path.exists(desktop_alt):
            expanded_path = desktop_alt
        else:
            return f"Path does not exist: {path}"
    try:
        subprocess.run(["open", expanded_path])
        return f"Opened {expanded_path}."
    except Exception as e:
        return f"Error opening path: {e}"

def search_web(query: str, max_results: int = 5, news: bool = False) -> tuple[list[dict[str, str]], str | None]:
    """Return live search results with their source URLs, or a useful error."""
    results = []
    try:
        try:
            from ddgs import DDGS
        except ImportError:
            from duckduckgo_search import DDGS

        with DDGS(timeout=8) as ddgs:
            raw_results = ddgs.news(query, max_results=max_results) if news else ddgs.text(query, max_results=max_results)
            for item in raw_results:
                title = str(item.get("title") or "").strip()
                url = str(item.get("url") or item.get("href") or "").strip()
                snippet = str(item.get("body") or item.get("description") or "").strip()
                if title and url:
                    results.append({"title": title, "url": url, "snippet": snippet})
        return results, None
    except ImportError:
        return [], "The web search package is missing. Install the project dependencies and restart J.A.R.V.I.S."
    except Exception as e:
        logger.exception("Web search failed")
        return [], str(e)
