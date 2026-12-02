import os
import re
import html
from pathlib import Path
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']
PROJECT_ROOT = Path(__file__).resolve().parent.parent
CREDENTIALS_PATHS = (
    Path(os.path.expanduser(os.environ.get('JARVIS_GOOGLE_CREDENTIALS', '~/.jarvis/credentials.json'))),
    Path(os.path.expanduser('~/.config/jarvis-mac/credentials.json')),
    PROJECT_ROOT / 'credentials.json',
)
TOKEN_PATH = os.path.expanduser('~/.jarvis/token.json')


def _credentials_path():
    return next((path for path in CREDENTIALS_PATHS if path.is_file()), None)


def has_gmail_token():
    return os.path.isfile(TOKEN_PATH)

def get_gmail_service():
    creds = None
    if os.path.exists(TOKEN_PATH):
        try:
            creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
        except Exception:
            creds = None
    if creds and not creds.valid and creds.expired and creds.refresh_token:
        try:
            creds.refresh(Request())
        except Exception:
            creds = None
    if not creds or not creds.valid:
        credentials_path = _credentials_path()
        if not credentials_path:
            return None
        flow = InstalledAppFlow.from_client_secrets_file(str(credentials_path), SCOPES)
        creds = flow.run_local_server(port=0)
        os.makedirs(os.path.dirname(TOKEN_PATH), exist_ok=True)
        with open(TOKEN_PATH, 'w') as token:
            token.write(creds.to_json())
    return build('gmail', 'v1', credentials=creds)


def connect_gmail():
    """Authorize Gmail read-only access and confirm the account is reachable."""
    try:
        service = get_gmail_service()
        if not service:
            return None, "Gmail is not connected. Add Google OAuth credentials, then try again."
        profile = service.users().getProfile(userId='me').execute()
        return profile.get('emailAddress', 'Gmail account'), None
    except Exception as e:
        return None, f"Unable to connect Gmail: {e}"

def clean_snippet(text):
    """Cleans HTML entities, zero-width characters, and compresses URLs."""
    if not text:
        return "No content preview available."
    text = html.unescape(text)
    text = re.sub(r'[\u200B-\u200D\uFEFF\u034F\s]+', ' ', text).strip()
    text = re.sub(r'https?://[^\s]+', '[Link Attachment]', text)
    return text

def fetch_recent_emails(max_results=10, unread_only=True):
    try:
        service = get_gmail_service()
        if not service:
            return [], "Gmail is not connected. Add a Google OAuth desktop client file, then connect."

        query_filter = 'is:unread' if unread_only else ''
        results = service.users().messages().list(userId='me', q=query_filter, maxResults=max_results).execute()
        messages = results.get('messages', [])
        emails = []
        for msg in messages:
            txt = service.users().messages().get(userId='me', id=msg['id'], format='metadata').execute()
            headers = txt.get('payload', {}).get('headers', [])
            headers = {header.get('name', '').casefold(): header.get('value', '') for header in headers}
            sender = headers.get('from', 'Unknown sender').split('<')[0].strip().replace('"', '')
            emails.append({
                'id': msg['id'],
                'sender': sender or 'Unknown sender',
                'subject': html.unescape(headers.get('subject', '')).strip() or 'No subject',
                'date': headers.get('date', ''),
                'snippet': clean_snippet(txt.get('snippet', '')),
            })
        return emails, None
    except Exception as e:
        return [], f"Unable to access Gmail: {e}"


def read_recent_emails(max_results=3, unread_only=False):
    emails, error = fetch_recent_emails(max_results=max_results, unread_only=unread_only)
    if error:
        if "not connected" in error.casefold():
            return "Gmail isn't connected yet, sir. Add your Google OAuth client file and I'll be able to read your mail."
        return error
    if not emails:
        state = "unread" if unread_only else "recent"
        return f"You have no {state} emails in your inbox, sir."

    summaries = [
        f"{email['sender']} sent {email['subject']}. {email['snippet']}"
        for email in emails
    ]
    label = "unread" if unread_only else "recent"
    return f"You have {len(emails)} {label} email{'s' if len(emails) != 1 else ''}. " + " ".join(summaries)
