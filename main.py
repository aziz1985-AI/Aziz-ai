from fastapi import FastAPI
from fastapi.responses import HTMLResponse
import os
import pickle
import html
import base64
import secrets
from email.utils import parseaddr
from datetime import datetime, timezone

from dotenv import load_dotenv
from openai import OpenAI

from google_auth_oauthlib.flow import InstalledAppFlow
from googleapiclient.discovery import build
from google.auth.transport.requests import Request

load_dotenv()

app = FastAPI()

client = OpenAI(api_key=os.getenv("OPENAI_API_KEY"))

SCOPES = [
    "https://www.googleapis.com/auth/gmail.readonly",
    "https://www.googleapis.com/auth/gmail.compose",
    "https://www.googleapis.com/auth/gmail.send",
    "https://www.googleapis.com/auth/calendar.readonly",
]

pending_sends = {}


def get_google_creds():
    creds = None

    if os.path.exists("token.pickle"):
        with open("token.pickle", "rb") as token:
            creds = pickle.load(token)

    if not creds or not creds.valid:
        if creds and creds.expired and creds.refresh_token:
            creds.refresh(Request())
        else:
            flow = InstalledAppFlow.from_client_secrets_file(
                "credentials.json",
                SCOPES
            )
            creds = flow.run_local_server(port=0)

        with open("token.pickle", "wb") as token:
            pickle.dump(creds, token)

    return creds


def get_gmail_service():
    creds = get_google_creds()
    return build("gmail", "v1", credentials=creds)


def get_calendar_service():
    creds = get_google_creds()
    return build("calendar", "v3", credentials=creds)


@app.get("/", response_class=HTMLResponse)
def home():
    with open("index.html", "r", encoding="utf-8") as f:
        return f.read()


@app.get("/emails")
def read_emails():
    service = get_gmail_service()

    results = service.users().messages().list(
        userId="me",
        maxResults=5
    ).execute()

    messages = results.get("messages", [])
    emails = []

    for msg in messages:
        msg_data = service.users().messages().get(
            userId="me",
            id=msg["id"]
        ).execute()

        headers = msg_data.get("payload", {}).get("headers", [])
        subject = ""
        sender = ""

        for h in headers:
            if h["name"] == "Subject":
                subject = h["value"]
            elif h["name"] == "From":
                sender = h["value"]

        snippet = msg_data.get("snippet", "")

        emails.append({
            "from": html.unescape(sender),
            "subject": html.unescape(subject),
            "snippet": html.unescape(snippet)
        })

    return {"emails": emails}


@app.get("/summary")
def summarize_emails():
    service = get_gmail_service()

    results = service.users().messages().list(
        userId="me",
        maxResults=5
    ).execute()

    messages = results.get("messages", [])
    email_blocks = []

    for msg in messages:
        msg_data = service.users().messages().get(
            userId="me",
            id=msg["id"]
        ).execute()

        headers = msg_data.get("payload", {}).get("headers", [])
        subject = ""
        sender = ""

        for h in headers:
            if h["name"] == "Subject":
                subject = h["value"]
            elif h["name"] == "From":
                sender = h["value"]

        snippet = msg_data.get("snippet", "")

        email_blocks.append(
            f"From: {html.unescape(sender)}\n"
            f"Subject: {html.unescape(subject)}\n"
            f"Snippet: {html.unescape(snippet)}"
        )

    combined_text = "\n\n---\n\n".join(email_blocks)

    prompt = f"""
You are an email assistant.
Summarize these emails briefly and clearly in bullet points.
Then identify which email seems most important and why.

Emails:
{combined_text}
"""

    response = client.responses.create(
        model="gpt-5",
        input=prompt
    )

    return {"summary": response.output_text}


@app.get("/reply")
def generate_reply(index: int = 0):
    service = get_gmail_service()

    results = service.users().messages().list(
        userId="me",
        maxResults=5
    ).execute()

    messages = results.get("messages", [])

    if index >= len(messages):
        return {"error": "Invalid index"}

    msg_data = service.users().messages().get(
        userId="me",
        id=messages[index]["id"]
    ).execute()

    headers = msg_data.get("payload", {}).get("headers", [])
    subject = ""
    sender = ""

    for h in headers:
        if h["name"] == "Subject":
            subject = h["value"]
        elif h["name"] == "From":
            sender = h["value"]

    snippet = msg_data.get("snippet", "")

    email_content = (
        f"From: {html.unescape(sender)}\n"
        f"Subject: {html.unescape(subject)}\n"
        f"Message: {html.unescape(snippet)}"
    )

    prompt = f"""
You are a professional email assistant.

Write a clear, polite, and useful reply to this email.
Keep it natural and not too long.

Email:
{email_content}
"""

    response = client.responses.create(
        model="gpt-5",
        input=prompt
    )

    return {
        "original_email": email_content,
        "suggested_reply": response.output_text
    }


@app.get("/draft")
def create_draft(index: int = 0):
    service = get_gmail_service()

    results = service.users().messages().list(
        userId="me",
        maxResults=5
    ).execute()

    messages = results.get("messages", [])

    if index >= len(messages):
        return {"error": "Invalid index"}

    msg_data = service.users().messages().get(
        userId="me",
        id=messages[index]["id"]
    ).execute()

    headers = msg_data.get("payload", {}).get("headers", [])
    subject = ""
    sender = ""

    for h in headers:
        if h["name"] == "Subject":
            subject = h["value"]
        elif h["name"] == "From":
            sender = h["value"]

    snippet = msg_data.get("snippet", "")

    email_content = (
        f"From: {html.unescape(sender)}\n"
        f"Subject: {html.unescape(subject)}\n"
        f"Message: {html.unescape(snippet)}"
    )

    prompt = f"""
You are a professional email assistant.

Write a clear, polite, and useful reply to this email.
Keep it natural and not too long.

Email:
{email_content}
"""

    response = client.responses.create(
        model="gpt-5",
        input=prompt
    )

    reply_text = response.output_text.strip()

    _, sender_email = parseaddr(sender)
    clean_subject = html.unescape(subject).strip()

    if not clean_subject.lower().startswith("re:"):
        reply_subject = f"Re: {clean_subject}"
    else:
        reply_subject = clean_subject

    raw_message = (
        f"To: {sender_email}\r\n"
        f"Subject: {reply_subject}\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n"
        f"\r\n"
        f"{reply_text}"
    )

    encoded_message = base64.urlsafe_b64encode(
        raw_message.encode("utf-8")
    ).decode("utf-8")

    draft_body = {
        "message": {
            "raw": encoded_message
        }
    }

    created_draft = service.users().drafts().create(
        userId="me",
        body=draft_body
    ).execute()

    return {
        "status": "Draft created successfully",
        "to": sender_email,
        "subject": reply_subject,
        "reply": reply_text,
        "draft_id": created_draft.get("id")
    }


@app.get("/calendar")
def get_calendar():
    service = get_calendar_service()

    now = datetime.now(timezone.utc).isoformat()

    events_result = service.events().list(
        calendarId="primary",
        timeMin=now,
        maxResults=10,
        singleEvents=True,
        orderBy="startTime"
    ).execute()

    events = events_result.get("items", [])
    output = []

    for event in events:
        start = event["start"].get("dateTime", event["start"].get("date"))
        summary = event.get("summary", "No title")

        output.append({
            "event": summary,
            "time": start
        })

    return {"events": output}


@app.get("/prepare_send")
def prepare_send(index: int = 0):
    service = get_gmail_service()

    results = service.users().messages().list(
        userId="me",
        maxResults=5
    ).execute()

    messages = results.get("messages", [])

    if index >= len(messages):
        return {"error": "Invalid index"}

    msg_data = service.users().messages().get(
        userId="me",
        id=messages[index]["id"]
    ).execute()

    headers = msg_data.get("payload", {}).get("headers", [])
    subject = ""
    sender = ""

    for h in headers:
        if h["name"] == "Subject":
            subject = h["value"]
        elif h["name"] == "From":
            sender = h["value"]

    snippet = msg_data.get("snippet", "")

    email_content = (
        f"From: {html.unescape(sender)}\n"
        f"Subject: {html.unescape(subject)}\n"
        f"Message: {html.unescape(snippet)}"
    )

    prompt = f"""
You are a professional email assistant.

Write a clear, polite, and useful reply to this email.
Keep it natural and not too long.

Email:
{email_content}
"""

    response = client.responses.create(
        model="gpt-5",
        input=prompt
    )

    reply_text = response.output_text.strip()

    _, sender_email = parseaddr(sender)
    clean_subject = html.unescape(subject).strip()

    if not clean_subject.lower().startswith("re:"):
        reply_subject = f"Re: {clean_subject}"
    else:
        reply_subject = clean_subject

    send_id = secrets.token_urlsafe(16)

    pending_sends[send_id] = {
        "to": sender_email,
        "subject": reply_subject,
        "body": reply_text
    }

    return {
        "status": "Ready to send",
        "send_id": send_id,
        "to": sender_email,
        "subject": reply_subject,
        "body": reply_text
    }


@app.get("/confirm_send")
def confirm_send(send_id: str):
    service = get_gmail_service()

    if send_id not in pending_sends:
        return {"error": "Invalid send_id"}

    email_data = pending_sends[send_id]

    raw_message = (
        f"To: {email_data['to']}\r\n"
        f"Subject: {email_data['subject']}\r\n"
        f"Content-Type: text/plain; charset=utf-8\r\n"
        f"\r\n"
        f"{email_data['body']}"
    )

    encoded_message = base64.urlsafe_b64encode(
        raw_message.encode("utf-8")
    ).decode("utf-8")

    send_body = {
        "raw": encoded_message
    }

    service.users().messages().send(
        userId="me",
        body=send_body
    ).execute()

    del pending_sends[send_id]

    return {"status": "Email sent successfully"}