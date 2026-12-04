import os
import re
import html
import base64
import threading
from email.message import EmailMessage
from email.utils import parseaddr
from pathlib import Path
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = [
    'https://www.googleapis.com/auth/gmail.modify',
    'https://www.googleapis.com/auth/gmail.send',
]
PROJECT_ROOT = Path(__file__).resolve().parent.parent
CREDENTIALS_PATHS = (
    Path(os.path.expanduser(os.environ.get('JARVIS_GOOGLE_CREDENTIALS', '~/.jarvis/credentials.json'))),
    Path(os.path.expanduser('~/.config/jarvis-mac/credentials.json')),
    PROJECT_ROOT / 'credentials.json',
)
TOKEN_PATH = os.path.expanduser('~/.jarvis/token.json')
_PENDING_ACTION = None
_PENDING_LOCK = threading.Lock()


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
    if creds and not set(SCOPES).issubset(set(creds.scopes or ())):
        # Read-only tokens cannot be silently upgraded to send or modify mail.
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
    try:
        os.chmod(TOKEN_PATH, 0o600)
    except OSError:
        pass
    return build('gmail', 'v1', credentials=creds)


def connect_gmail():
    """Authorize Gmail read, send, and delete access and confirm the account."""
    try:
        service = get_gmail_service()
        if not service:
            return None, "Gmail is not connected. Add Google OAuth credentials, then try again."
        profile = service.users().getProfile(userId='me').execute()
        return profile.get('emailAddress', 'Gmail account'), None
    except Exception as e:
        return None, f"Unable to connect Gmail: {e}"


def prepare_email_send(to, subject, body):
    """Stage an email and require a separate confirmation before sending."""
    global _PENDING_ACTION
    address = parseaddr(to.strip())[1]
    if not address or not re.fullmatch(r"[^\s@]+@[^\s@]+\.[^\s@]+", address):
        return "That doesn't look like a valid email address."
    subject, body = subject.strip(), body.strip()
    if not subject or not body:
        return "Include both a subject and a message body."
    with _PENDING_LOCK:
        _PENDING_ACTION = {"kind": "send", "to": address, "subject": subject, "body": body}
    return (f"Email prepared for {address}. Subject: {subject}. Message: {body}\n\n"
            "Say ‘confirm send’ to send it, or ‘cancel email action’ to discard it.")


def prepare_email_delete(subject_query):
    """Find one exact subject match and stage its deletion for confirmation."""
    global _PENDING_ACTION
    query = subject_query.strip().strip("\"'")
    if not query:
        return "Give me the email subject to find."
    try:
        service = get_gmail_service()
        if not service:
            return "Gmail isn't connected. Connect it from Notifications before deleting mail."
        matches = service.users().messages().list(
            userId="me", q=f'in:anywhere subject:"{query}"', maxResults=2
        ).execute().get("messages", [])
        if not matches:
            return f"I couldn't find an email with the subject {query}."
        if len(matches) != 1:
            return "More than one email matches that subject. Add a sender or a more specific subject so I can identify one message safely."
        details = service.users().messages().get(
            userId="me", id=matches[0]["id"], format="metadata",
            metadataHeaders=["From", "Subject", "Date"],
        ).execute()
        headers = {h.get("name", "").casefold(): h.get("value", "")
                   for h in details.get("payload", {}).get("headers", [])}
        with _PENDING_LOCK:
            _PENDING_ACTION = {"kind": "delete", "id": matches[0]["id"],
                               "from": headers.get("from", "Unknown sender"),
                               "subject": headers.get("subject", "No subject")}
        return (f"I found one email from {headers.get('from', 'Unknown sender')} titled “{headers.get('subject', 'No subject')}”.\n\n"
                "Say ‘confirm delete’ to move it to Trash, or ‘cancel email action’ to keep it.")
    except Exception as exc:
        return f"I couldn't prepare that deletion: {exc}"


def confirm_email_action(kind):
    global _PENDING_ACTION
    with _PENDING_LOCK:
        action = _PENDING_ACTION
        if not action or action.get("kind") != kind:
            return f"There isn't a pending email action to {kind}."
        _PENDING_ACTION = None
    try:
        service = get_gmail_service()
        if not service:
            return "Gmail isn't connected. Connect it from Notifications first."
        if kind == "send":
            message = EmailMessage()
            message["To"] = action["to"]
            message["Subject"] = action["subject"]
            message.set_content(action["body"])
            raw = base64.urlsafe_b64encode(message.as_bytes()).decode("ascii")
            service.users().messages().send(userId="me", body={"raw": raw}).execute()
            return f"Email sent to {action['to']} with subject {action['subject']}."
        service.users().messages().trash(userId="me", id=action["id"]).execute()
        return f"Moved “{action['subject']}” from {action['from']} to Trash."
    except Exception as exc:
        return f"The email action failed: {exc}"


def cancel_email_action():
    global _PENDING_ACTION
    with _PENDING_LOCK:
        existed = _PENDING_ACTION is not None
        _PENDING_ACTION = None
    return "Cancelled the pending email action." if existed else "There is no pending email action."


def handle_mail_command(query):
    text = query.strip()
    match = re.fullmatch(r"send email to (.+?) subject (.+?) body (.+)", text, re.I | re.S)
    if match:
        return prepare_email_send(*match.groups())
    match = re.fullmatch(r"delete email (?:with|matching) subject (.+)", text, re.I | re.S)
    if match:
        return prepare_email_delete(match.group(1))
    if re.fullmatch(r"confirm send", text, re.I):
        return confirm_email_action("send")
    if re.fullmatch(r"confirm delete", text, re.I):
        return confirm_email_action("delete")
    if re.fullmatch(r"cancel email action", text, re.I):
        return cancel_email_action()
    return None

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
