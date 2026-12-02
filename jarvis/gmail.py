import os
import glob
import base64
from google.auth.transport.requests import Request
from google.oauth2.credentials import Credentials
from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build

SCOPES = ['https://www.googleapis.com/auth/gmail.readonly']
TOKEN_PATH = os.path.expanduser('~/jarvis-mac/token.json')

def find_credentials_file():
    """Dynamically finds the client_secret_*.json file."""
    search_patterns = [
        os.path.expanduser('~/Desktop/Important Files/client_secret_*.json'),
        os.path.expanduser('~/Desktop/Important Files/*.json'),
        os.path.expanduser('~/jarvis-mac/credentials.json'),
        os.path.expanduser('~/jarvis-mac/client_secret_*.json')
    ]
    for pattern in search_patterns:
        matches = glob.glob(pattern)
        if matches:
            return matches[0]
    return None

def get_gmail_service():
    """Authenticates and returns the Gmail service object."""
    creds = None
    if os.path.exists(TOKEN_PATH):
        try:
            creds = Credentials.from_authorized_user_file(TOKEN_PATH, SCOPES)
        except Exception:
            creds = None

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            creds_file = find_credentials_file()
            if not creds_file:
                return None
            flow = InstalledAppFlow.from_client_secrets_file(creds_file, SCOPES)
            creds = flow.run_local_server(port=0)
            
        with open(TOKEN_PATH, 'w') as token:
            token.write(creds.to_json())

    return build('gmail', 'v1', credentials=creds)

def fetch_unread_emails(max_results=3):
    """Fetches and summarizes recent unread emails."""
    try:
        service = get_gmail_service()
        if not service:
            return "Gmail credentials not found in Desktop/Important Files. Please check your credentials file."

        results = service.users().messages().list(
            userId='me', q='is:unread', maxResults=max_results
        ).execute()
        messages = results.get('messages', [])

        if not messages:
            return "You have no unread emails, Mr. Stark."

        email_summaries = []
        for msg in messages:
            msg_data = service.users().messages().get(
                userId='me', id=msg['id'], format='metadata',
                metadataHeaders=['From', 'Subject', 'Date']
            ).execute()

            headers = msg_data.get('payload', {}).get('headers', [])
            subject = "No Subject"
            sender = "Unknown Sender"

            for h in headers:
                if h['name'] == 'Subject':
                    subject = h['value']
                elif h['name'] == 'From':
                    sender = h['value']

            snippet = msg_data.get('snippet', '')
            email_summaries.append(f"• From: {sender}\n  Subject: {subject}\n  Snippet: {snippet}")

        return "\n\n".join(email_summaries)

    except Exception as e:
        return f"Unable to access Gmail: {str(e)}"
