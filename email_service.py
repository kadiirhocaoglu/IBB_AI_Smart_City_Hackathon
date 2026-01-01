import os
import smtplib
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.mime.base import MIMEBase
from email import encoders
from dotenv import load_dotenv

load_dotenv()

class EmailService:
    def __init__(self):
        self.smtp_server = "smtp.gmail.com"
        self.smtp_port = 587
        self.sender_email = os.getenv("GMAIL_USER")
        self.sender_password = os.getenv("GMAIL_PASSWORD")

    def send_email_with_pdf(self, receiver_email: str, subject: str, body: str, pdf_path: str):
        """
        Sends an email with a PDF attachment.
        """
        if not self.sender_email or not self.sender_password:
            return {"success": False, "message": "GMAIL_USER or GMAIL_PASSWORD environment variables are not set."}

        if not os.path.exists(pdf_path):
            return {"success": False, "message": f"PDF file not found at: {pdf_path}"}

        # Create message
        message = MIMEMultipart()
        message["From"] = self.sender_email
        message["To"] = receiver_email
        message["Subject"] = subject

        # Add body
        message.attach(MIMEText(body, "plain"))

        # Add PDF attachment
        try:
            filename = os.path.basename(pdf_path)
            with open(pdf_path, "rb") as attachment:
                part = MIMEBase("application", "octet-stream")
                part.set_payload(attachment.read())
            
            encoders.encode_base64(part)
            part.add_header(
                "Content-Disposition",
                f"attachment; filename= {filename}",
            )
            message.attach(part)
        except Exception as e:
            return {"success": False, "message": f"Error attaching PDF: {str(e)}"}

        # Send email
        try:
            with smtplib.SMTP(self.smtp_server, self.smtp_port) as server:
                server.set_debuglevel(0)
                server.starttls()  # Secure the connection
                server.login(self.sender_email, self.sender_password)
                server.send_message(message)
            return {"success": True, "message": "Email sent successfully!"}
        except smtplib.SMTPAuthenticationError:
            return {"success": False, "message": "Authentication failed. Check your App Password."}
        except Exception as e:
            return {"success": False, "message": f"Failed to send email: {str(e)}"}
