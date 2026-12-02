"""Google Gmail/Calendar read-only access via official API."""

import os
import logging
from pathlib import Path
from typing import List, Dict, Any, Optional

from jarvis.config import load_config

logger = logging.getLogger(__name__)

try:
    from google.auth.transport.requests import Request
    from google.oauth2.credentials import Credentials
    from google_auth_oauthlib.flow import InstalledAppFlow
    from googleapiclient.discovery import build
    from googleapiclient.errors import HttpError
    GOOGLE_AVAILABLE = True
except ImportError:
    GOOGLE_AVAILABLE = False
    logger.warning("Google API packages not installed. Run: pip install google-auth google-auth-oauthlib google-api-python-client")


class GoogleConnector:
    """Base class for Google API connectors."""

    def __init__(self, service_name: str, version: str, scopes: List[str]):
        self.service_name = service_name
        self.version = version
        self.scopes = scopes
        self._service = None
        self._credentials = None

    def _get_credentials_path(self) -> Path:
        config = load_config()
        conn_cfg = config.get("connectors", {}).get(self.service_name, {})
        path_str = conn_cfg.get("credentials_path", f"~/.config/jarvis-mac/credentials.json")
        return Path(path_str).expanduser()

    def _get_token_path(self) -> Path:
        config = load_config()
        conn_cfg = config.get("connectors", {}).get(self.service_name, {})
        path_str = conn_cfg.get("token_path", f"~/.config/jarvis-mac/token_{self.service_name}.json")
        return Path(path_str).expanduser()

    def authenticate(self) -> bool:
        """Authenticate and return True if successful."""
        if not GOOGLE_AVAILABLE:
            logger.error("Google API packages not installed")
            return False

        creds_path = self._get_credentials_path()
        token_path = self._get_token_path()

        if not creds_path.exists():
            logger.error(
                f"Google credentials.json not found at {creds_path}.\n"
                f"1. Go to https://console.cloud.google.com/\n"
                f"2. Create a project and enable {self.service_name} API\n"
                f"3. Create OAuth 2.0 credentials (Desktop app)\n"
                f"4. Download as credentials.json and place at {creds_path}"
            )
            return False

        creds = None
        if token_path.exists():
            try:
                creds = Credentials.from_authorized_user_file(str(token_path), self.scopes)
            except Exception as e:
                logger.warning(f"Failed to load token: {e}")

        if not creds or not creds.valid:
            if creds and creds.expired and creds.refresh_token:
                try:
                    creds.refresh(Request())
                except Exception as e:
                    logger.warning(f"Token refresh failed: {e}")
                    creds = None

            if not creds:
                try:
                    flow = InstalledAppFlow.from_client_secrets_file(str(creds_path), self.scopes)
                    creds = flow.run_local_server(port=0)
                except Exception as e:
                    logger.error(f"OAuth flow failed: {e}")
                    return False

            token_path.parent.mkdir(parents=True, exist_ok=True)
            with open(token_path, "w") as f:
                f.write(creds.to_json())

        self._credentials = creds
        return True

    def get_service(self):
        """Get authenticated service instance."""
        if self._service is None:
            if not self.authenticate():
                raise RuntimeError(f"Failed to authenticate {self.service_name}")
            self._service = build(self.service_name, self.version, credentials=self._credentials)
        return self._service


class GmailConnector(GoogleConnector):
    """Gmail read-only access."""

    def __init__(self):
        config = load_config()
        gmail_cfg = config.get("connectors", {}).get("gmail", {})
        scopes = gmail_cfg.get("scopes", ["https://www.googleapis.com/auth/gmail.readonly"])
        super().__init__("gmail", "v1", scopes)

    def list_messages(self, query: str = "", max_results: int = 10) -> List[Dict[str, Any]]:
        """List messages matching query."""
        try:
            service = self.get_service()
            results = service.users().messages().list(
                userId="me", q=query, maxResults=max_results
            ).execute()
            messages = results.get("messages", [])

            detailed = []
            for msg in messages:
                detail = service.users().messages().get(userId="me", id=msg["id"], format="metadata").execute()
                headers = {h["name"]: h["value"] for h in detail.get("payload", {}).get("headers", [])}
                detailed.append({
                    "id": msg["id"],
                    "thread_id": msg["threadId"],
                    "subject": headers.get("Subject", ""),
                    "from": headers.get("From", ""),
                    "date": headers.get("Date", ""),
                    "snippet": detail.get("snippet", ""),
                })
            return detailed
        except HttpError as e:
            logger.error(f"Gmail API error: {e}")
            return []

    def get_message(self, message_id: str) -> Optional[Dict[str, Any]]:
        """Get full message by ID."""
        try:
            service = self.get_service()
            msg = service.users().messages().get(userId="me", id=message_id, format="full").execute()
            payload = msg.get("payload", {})
            headers = {h["name"]: h["value"] for h in payload.get("headers", [])}
            body = self._extract_body(payload)
            return {
                "id": msg["id"],
                "thread_id": msg["threadId"],
                "subject": headers.get("Subject", ""),
                "from": headers.get("From", ""),
                "to": headers.get("To", ""),
                "date": headers.get("Date", ""),
                "body": body,
            }
        except HttpError as e:
            logger.error(f"Gmail get_message error: {e}")
            return None

    def _extract_body(self, payload: Dict) -> str:
        """Extract text body from message payload."""
        if "parts" in payload:
            for part in payload["parts"]:
                if part.get("mimeType") == "text/plain":
                    data = part.get("body", {}).get("data", "")
                    if data:
                        import base64
                        return base64.urlsafe_b64decode(data).decode("utf-8", errors="ignore")
                elif part.get("mimeType", "").startswith("multipart/"):
                    return self._extract_body(part)
        elif payload.get("mimeType") == "text/plain":
            data = payload.get("body", {}).get("data", "")
            if data:
                import base64
                return base64.urlsafe_b64decode(data).decode("utf-8", errors="ignore")
        return ""


class CalendarConnector(GoogleConnector):
    """Calendar read-only access."""

    def __init__(self):
        config = load_config()
        cal_cfg = config.get("connectors", {}).get("calendar", {})
        scopes = cal_cfg.get("scopes", ["https://www.googleapis.com/auth/calendar.readonly"])
        super().__init__("calendar", "v3", scopes)

    def list_events(self, max_results: int = 10, time_min: Optional[str] = None) -> List[Dict[str, Any]]:
        """List upcoming events."""
        try:
            service = self.get_service()
            from datetime import datetime, timezone
            if time_min is None:
                time_min = datetime.now(timezone.utc).isoformat()

            events_result = service.events().list(
                calendarId="primary",
                timeMin=time_min,
                maxResults=max_results,
                singleEvents=True,
                orderBy="startTime",
            ).execute()

            events = events_result.get("items", [])
            return [{
                "id": e["id"],
                "summary": e.get("summary", "No title"),
                "start": e["start"].get("dateTime", e["start"].get("date")),
                "end": e["end"].get("dateTime", e["end"].get("date")),
                "location": e.get("location", ""),
                "description": e.get("description", ""),
            } for e in events]
        except HttpError as e:
            logger.error(f"Calendar API error: {e}")
            return []


_gmail_connector: Optional[GmailConnector] = None
_calendar_connector: Optional[CalendarConnector] = None


def get_gmail() -> Optional[GmailConnector]:
    """Get Gmail connector if enabled."""
    global _gmail_connector
    config = load_config()
    if not config.get("connectors", {}).get("gmail", {}).get("enabled", False):
        return None
    if _gmail_connector is None:
        _gmail_connector = GmailConnector()
    return _gmail_connector


def get_calendar() -> Optional[CalendarConnector]:
    """Get Calendar connector if enabled."""
    global _calendar_connector
    config = load_config()
    if not config.get("connectors", {}).get("calendar", {}).get("enabled", False):
        return None
    if _calendar_connector is None:
        _calendar_connector = CalendarConnector()
    return _calendar_connector


if __name__ == "__main__":
    logging.basicConfig(level=logging.DEBUG)
    print("Testing Google connectors...")
    gmail = get_gmail()
    if gmail:
        msgs = gmail.list_messages("is:unread", max_results=3)
        print(f"Unread messages: {len(msgs)}")
        for m in msgs:
            print(f"  {m['from']}: {m['subject']}")
    else:
        print("Gmail not enabled in config")

    cal = get_calendar()
    if cal:
        events = cal.list_events(max_results=3)
        print(f"Upcoming events: {len(events)}")
        for e in events:
            print(f"  {e['start']}: {e['summary']}")
    else:
        print("Calendar not enabled in config")