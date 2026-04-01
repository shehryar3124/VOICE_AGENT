import json
import requests

# ---------------------------------------------------------
# Tool Implementations (The actual Python functions)
# ---------------------------------------------------------

def send_email(to_email: str, subject: str, body: str) -> str:
    """Sends an email using the Royal Cyber Azure API endpoint."""
    url = "https://nouraa-ai-func.azurewebsites.net/api/email/send"
    
    headers = {
        "x-internal-key": "test123token",
        "Content-Type": "application/json"
    }
    
    payload = {
        "to_email": to_email,
        "subject": subject,
        "body": body
    }

    try:
        # Make the POST request to Adeen's Azure endpoint
        response = requests.post(url, headers=headers, json=payload, timeout=10)
        response.raise_for_status() # Raises an error if the status is not 200 OK
        
        return json.dumps({"status": "success", "message": f"Email sent to {to_email} via Azure API"})
    except requests.exceptions.RequestException as e:
        return json.dumps({"status": "error", "message": str(e)})

# A dictionary to map the function name
AVAILABLE_TOOLS = {
    "send_email": send_email
}

# ---------------------------------------------------------
# Tool Registry (The JSON Schema for OpenAI)
# ---------------------------------------------------------
TOOL_DEFINITIONS = [
    {
        "type": "function",
        "function": {
            "name": "send_email",
            "description": "Send an email to a user. Use this when the user asks to email them a summary, link, or status update.",
            "parameters": {
                "type": "object",
                "properties": {
                    "to_email": {
                        "type": "string",
                        "description": "The email address of the recipient."
                    },
                    "subject": {
                        "type": "string",
                        "description": "A short, professional subject line."
                    },
                    "body": {
                        "type": "string",
                        "description": "The main text content of the email."
                    }
                },
                "required": ["to_email", "subject", "body"]
            }
        }
    }
]