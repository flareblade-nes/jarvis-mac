import os
import re
import html
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']
CREDENTIALS_PATH = os.path.expanduser('~/.jarvis/credentials.json')
TOKEN_PATH = os.path.expanduser('~/.jarvis/token.json')

def get_gmail_service():
    creds = None
    if os.path.exists(TOKEN_PATH):
        creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            if not os.path.exists(CREDENTIALS_PATH):
                return None
            flow = InstalledAppFlow.from_client_secrets_file(CREDENTIALS_PATH, SCOPES)
            creds = flow.run_local_server(port=0)
        with open(TOKEN_PATH, 'w') as token:
            token.write(creds.to_json())
    return build('gmail', 'v1', credentials=creds)

def clean_snippet(text):
    """Cleans HTML entities, zero-width characters, and compresses URLs."""
    if not text:
        return "No content preview available."
    text = html.unescape(text)
    text = re.sub(r'[\u200B-\u200D\uFEFF\u034F\s]+', ' ', text).strip()
    text = re.sub(r'https?://[^\s]+', '[Link Attachment]', text)
    return text

def read_recent_emails(max_results=3, unread_only=False):
    service = get_gmail_service()
    if not service:
        return "Gmail credentials not found. Please verify ~/.jarvis/credentials.json is configured."

    try:
        query_filter = 'is:unread' if unread_only else ''
        results = service.users().messages().list(userId='me', q=query_filter, maxResults=max_results).execute()
        messages = results.get('messages', [])

        if not messages:
            state = "unread" if unread_only else "recent"
            return f"You have no {state} emails in your inbox, sir."

        summaries = []
        for i, msg in enumerate(messages, 1):
            txt = service.users().messages().get(userId='me', id=msg['id'], format='metadata').execute()
            headers = txt.get('payload', {}).get('headers', [])
            
            subject = "No Subject"
            sender = "Unknown Sender"
            for h in headers:
                if h['name'] == 'Subject':
                    subject = html.unescape(h['value']).strip() or "No Subject"
                elif h['name'] == 'From':
                    sender = h['value'].split('<')[0].strip().replace('"', '')

            raw_snippet = txt.get('snippet', '')
            snippet = clean_snippet(raw_snippet)
            
            summaries.append(f"\n[{i}] SENDER: {sender}\n    SUBJECT: {subject}\n    BRIEF: {snippet}")

        label = "unread" if unread_only else "most recent"
        return f"Retrieved {len(messages)} {label} email(s):" + "".join(summaries)
    except Exception as e:
        return f"Error accessing email service: {e}"
