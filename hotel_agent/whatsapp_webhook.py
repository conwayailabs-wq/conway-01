#!/usr/bin/env python3
"""Webhook WhatsApp do Conway Hotel Agent — servidor stdlib, sem dependências.

Liga o número do hotel (Cloud API / parceiro oficial com coexistência) ao
cérebro em hotel_agent.py:

  Meta/parceiro ──GET  ?hub.mode=subscribe&hub.verify_token=...&hub.challenge=N
                ──POST payload messages[] ──► agente ──► resposta + resumo dono

Segurança e honestidade:
- GET só devolve challenge com verify token certo (senão 403).
- POST valida X-Hub-Signature-256 (HMAC do app secret) quando configurado.
- Dedupe por message_id: reentrega da Meta não responde duas vezes.
- Sem WHATSAPP_TOKEN/WHATSAPP_PHONE_ID corre em DRY-RUN: regista a resposta
  que enviaria, não envia nada. Nunca inventa envio.
- Áudio sem transcritor configurado: pede texto e deixa recado (não finge
  que ouviu). Transcrição liga-se depois (faster-whisper) sem mudar o resto.
- Resumos do dono vão para outbox JSONL (painel/Muse lê e aprova).

Uso:
  WHATSAPP_VERIFY_TOKEN=... HOTEL_CONFIG=hotel_config.json \
  python3 whatsapp_webhook.py --port 8788
  # enviar a sério: + WHATSAPP_TOKEN=... WHATSAPP_PHONE_ID=... WHATSAPP_APP_SECRET=...
Segredos só por ambiente/servidor, nunca no chat nem no código.
"""
from __future__ import annotations

import argparse
import hashlib
import hmac
import json
import os
import sys
import urllib.request
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from urllib.parse import parse_qs, urlparse

sys.path.insert(0, str(Path(__file__).resolve().parent))
try:
    from hotel_agent.hotel_agent import HotelConfig, handle_message
except ImportError:  # script solto dentro de hotel_agent/
    from hotel_agent import HotelConfig, handle_message  # noqa: E402


class WhatsAppHotelService:
    def __init__(self, config: HotelConfig, verify_token: str = "",
                 app_secret: str = "", access_token: str = "",
                 phone_number_id: str = "", outbox_path: str = ""):
        self.config = config
        self.verify_token = verify_token
        self.app_secret = app_secret
        self.access_token = access_token
        self.phone_number_id = phone_number_id
        self.outbox_path = outbox_path
        self.seen_ids: set[str] = set()
        self.sent: list[dict] = []          # registo (dry-run e real)

    # ------------------------------------------------ verificação Meta (GET)
    def verify(self, params: dict) -> tuple[int, str]:
        mode = params.get("hub.mode", [""])[0]
        token = params.get("hub.verify_token", [""])[0]
        challenge = params.get("hub.challenge", [""])[0]
        if mode == "subscribe" and self.verify_token and \
                hmac.compare_digest(token, self.verify_token):
            return 200, challenge
        return 403, "verify failed"

    # ------------------------------------------------ assinatura (POST)
    def signature_ok(self, raw_body: bytes, header: str) -> bool:
        if not self.app_secret:
            return True  # sem secret configurado: modo teste local
        if not header.startswith("sha256="):
            return False
        expected = hmac.new(self.app_secret.encode(), raw_body,
                            hashlib.sha256).hexdigest()
        return hmac.compare_digest(header[7:], expected)

    # ------------------------------------------------ payload Meta
    def process_payload(self, payload: dict) -> list[dict]:
        """Devolve um resultado por mensagem nova; ignora status callbacks."""
        results = []
        for entry in payload.get("entry", []):
            for change in entry.get("changes", []):
                value = change.get("value", {})
                for msg in value.get("messages", []):
                    result = self._process_message(msg)
                    if result is not None:
                        results.append(result)
        return results

    def _process_message(self, msg: dict) -> dict | None:
        message_id = msg.get("id", "")
        if message_id and message_id in self.seen_ids:
            return None                     # reentrega Meta: não duplicar
        if message_id:
            self.seen_ids.add(message_id)
        sender = msg.get("from", "")
        mtype = msg.get("type", "")
        if mtype == "text":
            text = msg.get("text", {}).get("body", "")
            result = handle_message(self.config, "whatsapp_texto", text,
                                    sender=sender, message_id=message_id)
        elif mtype == "audio":
            # Sem transcritor ligado: honesto, pede texto + recado.
            result = handle_message(self.config, "whatsapp_audio", "",
                                    sender=sender, message_id=message_id,
                                    is_audio=True)
            result["audio_media_id"] = msg.get("audio", {}).get("id", "")
        else:
            result = handle_message(self.config, f"whatsapp_{mtype or 'outro'}",
                                    "", sender=sender, message_id=message_id)
            result["tipo"] = "tipo_nao_suportado"
            result["estado"] = "recado_rececao"
        reply = (result["saudacao_ia"] + " " + result["resposta"]).strip()
        result["envio"] = self.send_text(sender, reply) if reply else \
            {"modo": "sem_resposta", "para": sender}
        self._write_outbox(result)
        return result

    # ------------------------------------------------ envio Cloud API
    def send_text(self, to: str, body: str) -> dict:
        if not (self.access_token and self.phone_number_id):
            record = {"modo": "dry_run", "para": to, "texto": body,
                      "ts": datetime.now(timezone.utc).isoformat()}
            self.sent.append(record)
            return record
        request = urllib.request.Request(
            f"https://graph.facebook.com/v21.0/{self.phone_number_id}/messages",
            data=json.dumps({
                "messaging_product": "whatsapp",
                "recipient_type": "individual",
                "to": to,
                "type": "text",
                "text": {"body": body},
            }).encode(),
            headers={"Authorization": f"Bearer {self.access_token}",
                     "Content-Type": "application/json"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(request, timeout=15) as resp:
                data = json.loads(resp.read().decode())
            record = {"modo": "enviado", "para": to,
                      "wamid": data.get("messages", [{}])[0].get("id", "")}
        except Exception as exc:            # nunca fingir envio
            record = {"modo": "erro_envio", "para": to, "erro": str(exc)[:200]}
        self.sent.append(record)
        return record

    def _write_outbox(self, result: dict) -> None:
        if not self.outbox_path:
            return
        with open(self.outbox_path, "a", encoding="utf-8") as fh:
            fh.write(json.dumps(result, ensure_ascii=False) + "\n")


def make_handler(service: WhatsAppHotelService):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, *args):       # silêncio, sem logs com PII
            pass

        def do_GET(self):
            parsed = urlparse(self.path)
            if parsed.path.rstrip("/") in ("/health", ""):
                return self._send(200, json.dumps(
                    {"ok": True, "hotel": service.config.name,
                     "dry_run": not service.access_token}))
            status, body = service.verify(parse_qs(parsed.query))
            self._send(status, body)

        def do_POST(self):
            length = int(self.headers.get("Content-Length", 0))
            raw = self.rfile.read(length)
            if not service.signature_ok(
                    raw, self.headers.get("X-Hub-Signature-256", "")):
                return self._send(403, "bad signature")
            try:
                payload = json.loads(raw.decode() or "{}")
            except json.JSONDecodeError:
                return self._send(400, "bad json")
            results = service.process_payload(payload)
            self._send(200, json.dumps(
                {"ok": True, "processadas": len(results),
                 "tipos": [r["tipo"] for r in results]}, ensure_ascii=False))

        def _send(self, status: int, body: str):
            data = body.encode()
            self.send_response(status)
            self.send_header("Content-Type", "text/plain; charset=utf-8")
            self.send_header("Content-Length", str(len(data)))
            self.end_headers()
            self.wfile.write(data)

    return Handler


def main() -> int:
    parser = argparse.ArgumentParser(description="Conway Hotel Agent — webhook WhatsApp")
    parser.add_argument("--port", type=int, default=8788)
    parser.add_argument("--config", default=os.environ.get(
        "HOTEL_CONFIG", str(Path(__file__).with_name("hotel_config.example.json"))))
    args = parser.parse_args()
    service = WhatsAppHotelService(
        config=HotelConfig.from_json(args.config),
        verify_token=os.environ.get("WHATSAPP_VERIFY_TOKEN", ""),
        app_secret=os.environ.get("WHATSAPP_APP_SECRET", ""),
        access_token=os.environ.get("WHATSAPP_TOKEN", ""),
        phone_number_id=os.environ.get("WHATSAPP_PHONE_ID", ""),
        outbox_path=os.environ.get("HOTEL_OUTBOX", "hotel_outbox.jsonl"),
    )
    mode = "ENVIO REAL" if service.access_token else "DRY-RUN (não envia)"
    print(f"Hotel {service.config.name} · webhook :{args.port} · {mode}")
    ThreadingHTTPServer(("0.0.0.0", args.port), make_handler(service)).serve_forever()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
