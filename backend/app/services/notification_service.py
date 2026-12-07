import logging
import smtplib
from email.message import EmailMessage

from app.core.config import settings
from app.models.kyc import KycStatus

logger = logging.getLogger("kyc.notifications")


class NotificationService:
    def send_kyc_status_email(
        self,
        recipient_email: str,
        full_name: str | None,
        status: KycStatus,
        review_notes: str | None = None,
    ) -> None:
        display_name = full_name or recipient_email

        if status == KycStatus.APPROVED:
            subject = "Votre vérification d'identité (KYC) est approuvée"
            body = (
                f"Bonjour {display_name},\n\n"
                "Votre dossier de vérification d'identité (KYC) a été validé avec succès.\n"
                "Vous pouvez désormais accéder à l'ensemble des services.\n"
            )
        elif status == KycStatus.REJECTED:
            subject = "Votre vérification d'identité (KYC) a été refusée"
            reason = f"\nMotif : {review_notes}\n" if review_notes else "\n"
            body = (
                f"Bonjour {display_name},\n\n"
                "Votre dossier de vérification d'identité n'a pas pu être validé."
                f"{reason}"
                "Vous pouvez soumettre de nouveaux documents depuis votre espace.\n"
            )
        else:
            subject = f"Mise à jour de votre dossier KYC : {status.value}"
            body = f"Bonjour {display_name},\n\nLe statut de votre dossier KYC est désormais : {status.value}.\n"

        if not settings.SMTP_HOST:
            logger.info("[EMAIL SIMULÉ] À=%s | Sujet=%s | Corps=%s", recipient_email, subject, body.strip())
            return

        msg = EmailMessage()
        msg["Subject"] = subject
        msg["From"] = settings.SMTP_FROM
        msg["To"] = recipient_email
        msg.set_content(body)

        with smtplib.SMTP(settings.SMTP_HOST, settings.SMTP_PORT, timeout=10) as server:
            server.starttls()
            if settings.SMTP_USER and settings.SMTP_PASSWORD:
                server.login(settings.SMTP_USER, settings.SMTP_PASSWORD)
            server.send_message(msg)


notification_service = NotificationService()
