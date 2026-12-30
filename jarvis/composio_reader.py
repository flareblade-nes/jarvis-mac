"""Read connected application data through Composio's session API.

The catalog describes the operations Jarvis currently supports. Add entries
here to expose more read operations without changing the conversation flow.
"""

import json
import logging
import os
import re

logger = logging.getLogger(__name__)


READ_OPERATIONS = {
    "github": ("GITHUB_LIST_PULL_REQUESTS", "GITHUB_LIST_REPOSITORIES_FOR_THE_AUTHENTICATED_USER"),
    "slack": ("SLACK_SEARCH_MESSAGES", "SLACK_FETCH_CONVERSATION_HISTORY"),
    "gmail": ("GMAIL_FETCH_EMAILS",),
    "google calendar": ("GOOGLECALENDAR_LIST_EVENTS",),
    "google drive": ("GOOGLEDRIVE_FIND_FILE",),
    "notion": ("NOTION_SEARCH_NOTION_PAGE",),
    "linear": ("LINEAR_SEARCH_ISSUES", "LINEAR_LIST_LINEAR_ISSUES"),
    "todoist": ("TODOIST_GET_ALL_TASKS",),
    "trello": ("TRELLO_GET_MEMBERS_BOARDS_BY_ID_MEMBER_BY_FILTER",),
}
TOOLKITS = {"google calendar": "googlecalendar", "google drive": "googledrive"}


def matching_app(query):
    """Recognize requests to retrieve data from a named connected app."""
    if not re.match(r"\s*(?:please\s+)?(?:show|list|find|search|read|get|summarize|what|which)\b", query, re.I):
        return None
    if re.match(r"\s*(?:please\s+)?(?:show|tell me)\s+(?:how|about)\b", query, re.I):
        return None
    if re.match(r"\s*(?:what|which)\s+(?:is|are)\s+(?:a|an|the)?\s*(?:github|slack|gmail|google calendar|google drive)\s*[?.!]*$", query, re.I):
        return None
    for app in READ_OPERATIONS:
        if re.search(r"\b" + re.escape(app) + r"\b", query, re.I):
            if app in {"gmail", "google calendar", "google drive"} and "composio" not in query.casefold():
                continue
            return app
    return None


def _as_dict(value):
    if isinstance(value, dict):
        return value
    return value.model_dump(mode="json")


class ComposioReader:
    def __init__(self, sdk_factory=None):
        self.sdk_factory = sdk_factory

    def read(self, app, query, choose_tool):
        """Return retrieved data or a user-facing explanation of the failure."""
        if app not in READ_OPERATIONS:
            return None, "That app is not available in the connected reader."
        try:
            factory = self.sdk_factory
            if factory is None:
                from composio import Composio
                factory = Composio
            sdk = factory()
            toolkit = TOOLKITS.get(app, app)
            session = sdk.create(user_id=os.environ.get("COMPOSIO_USER_ID", "jarvis-local"), toolkits=[toolkit])
            schemas = {slug: _as_dict(sdk.tools.get_raw_composio_tool_by_slug(slug))
                       for slug in READ_OPERATIONS[app]}
            selection = choose_tool(query, schemas)
            if not isinstance(selection, dict) or selection.get("tool") not in schemas:
                return None, "I need more detail to select a supported read operation. Please specify what to retrieve."
            arguments = selection.get("arguments")
            if not isinstance(arguments, dict):
                return None, "I couldn't determine the required details. Please specify the item or location."
            result = _as_dict(session.execute(tool_slug=selection["tool"], arguments=arguments))
            if result.get("result_type") != "completed":
                logger.info("Composio read did not complete: %s", selection["tool"])
                return None, f"I couldn't retrieve data from {app}. Check the Composio connection and try again."
            logger.info("Composio read completed: %s", selection["tool"])
            return result.get("data") or {}, None
        except ImportError:
            return None, "The Composio SDK is unavailable. Install the project dependencies with Python 3.11 or newer."
        except Exception:
            # Provider exceptions may contain request details. Do not print them.
            logger.info("Composio read failed for %s", app)
            return None, f"I couldn't retrieve data from {app}. Check the Composio connection and try again."


def parse_selection(text):
    try:
        return json.loads(text.strip())
    except (ValueError, AttributeError):
        return None
