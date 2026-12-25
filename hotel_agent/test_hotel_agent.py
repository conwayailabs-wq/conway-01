#!/usr/bin/env python3
"""Testes do Conway Hotel Agent (cérebro + webhook WhatsApp). Stdlib apenas.
Uso: python3 -m unittest test_hotel_agent -v   (nesta pasta)
"""
import hashlib
import hmac
import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from hotel_agent import HotelConfig, detect_lang, handle_message
from whatsapp_webhook import WhatsAppHotelService

CONFIG = HotelConfig.from_json(
    Path(__file__).with_name("hotel_config.example.json"))


def payload(mid, body, sender="351912345678", mtype="text"):
    msg = {"id": mid, "from": sender, "type": mtype}
    if mtype == "text":
        msg["text"] = {"body": body}
    elif mtype == "audio":
        msg["audio"] = {"id": "media-123", "mime_type": "audio/ogg"}
    return {"entry": [{"changes": [{"value": {"messages": [msg]}}]}]}


class TestLinguas(unittest.TestCase):
    def test_detecta_5_linguas(self):
        self.assertEqual(detect_lang("Boa noite, quero reservar um quarto"), "pt")
        self.assertEqual(detect_lang("Hello, I want to book a room please"), "en")
        self.assertEqual(detect_lang("Hola, quiero reservar una habitacion"), "es")
        self.assertEqual(detect_lang("Bonjour, je veux reserver une chambre"), "fr")
        self.assertEqual(detect_lang("Hallo, ich moechte ein Zimmer buchen"), "de")


class TestCerebro(unittest.TestCase):
    def test_reserva_pendente_sem_preco(self):
        r = handle_message(CONFIG, "whatsapp_texto",
                           "Boa noite, quero reservar quarto duplo 12 a 14 setembro, 2 pessoas",
                           sender="351912345678")
        self.assertEqual(r["tipo"], "pedido_reserva_pendente")
        self.assertEqual(r["estado"], "aguarda_aprovacao_humana")
        self.assertFalse(r["preco_confirmado"])
        self.assertFalse(r["disponibilidade_confirmada"])
        self.assertEqual(r["pessoas"], 2)
        self.assertIn("inteligência artificial", r["saudacao_ia"])
        self.assertIn("confirmar disponibilidade e preço", r["resumo_dono"])
        self.assertEqual(r["cliente"], "351***678")   # número mascarado

    def test_faq_ingles(self):
        r = handle_message(CONFIG, "whatsapp_texto",
                           "Hello, do you have parking and breakfast included?")
        self.assertEqual(r["lingua"], "en")
        self.assertEqual(r["tipo"], "faq")
        self.assertIn("parking", r["resposta"].lower())
        self.assertIn("Breakfast", r["resposta"])

    def test_faq_espanhol_animais(self):
        r = handle_message(CONFIG, "whatsapp_texto", "Hola, puedo llevar mi perro de 8 kg?")
        self.assertEqual(r["lingua"], "es")
        self.assertIn("10 kg", r["resposta"])

    def test_faq_frances_e_alemao(self):
        r = handle_message(CONFIG, "whatsapp_texto", "Bonjour, le petit dejeuner est inclus ?")
        self.assertEqual(r["lingua"], "fr")
        self.assertIn("Petit-déjeuner", r["resposta"])
        r = handle_message(CONFIG, "whatsapp_texto", "Hallo, gibt es einen Parkplatz und Fruehstueck?")
        self.assertEqual(r["lingua"], "de")
        self.assertIn("Parkplatz", r["resposta"])

    def test_reserva_frances_pessoas_nao_e_humano(self):
        r = handle_message(CONFIG, "whatsapp_texto",
                           "Bonjour, je veux reserver une chambre pour 2 personnes")
        self.assertEqual(r["tipo"], "pedido_reserva_pendente")
        self.assertEqual(r["pessoas"], 2)

    def test_humano_e_urgente(self):
        r = handle_message(CONFIG, "whatsapp_texto", "Quero falar com uma pessoa da rececao")
        self.assertEqual(r["estado"], "transferir_humano")
        r = handle_message(CONFIG, "whatsapp_texto", "Estou fechado fora do quarto, urgente")
        self.assertEqual(r["estado"], "transferir_humano_ou_112")
        self.assertIn("112", r["resposta"])
        self.assertIn("URGENTE", r["resumo_dono"])

    def test_desconhecido_nao_inventa(self):
        r = handle_message(CONFIG, "whatsapp_texto", "Qual é a temperatura da piscina amanhã?")
        self.assertEqual(r["estado"], "recado_rececao")
        self.assertIn("informação aprovada", r["resposta"])

    def test_audio_sem_transcricao_honesto(self):
        r = handle_message(CONFIG, "whatsapp_audio", "", is_audio=True)
        self.assertEqual(r["tipo"], "audio_sem_transcricao")
        self.assertIn("nota de voz", r["resposta"])

    def test_kill_switch(self):
        off = HotelConfig(name="X", kill_switch=True)
        r = handle_message(off, "whatsapp_texto", "Boa noite")
        self.assertEqual(r["estado"], "kill_switch")
        self.assertEqual(r["resposta"], "")


class TestWebhook(unittest.TestCase):
    def setUp(self):
        self.svc = WhatsAppHotelService(CONFIG, verify_token="segredo-teste",
                                        app_secret="app-secret-teste")

    def test_verify_challenge(self):
        status, body = self.svc.verify(
            {"hub.mode": ["subscribe"], "hub.verify_token": ["segredo-teste"],
             "hub.challenge": ["12345"]})
        self.assertEqual((status, body), (200, "12345"))
        status, _ = self.svc.verify(
            {"hub.mode": ["subscribe"], "hub.verify_token": ["errado"],
             "hub.challenge": ["12345"]})
        self.assertEqual(status, 403)

    def test_assinatura_hmac(self):
        raw = json.dumps(payload("wamid.1", "Boa noite")).encode()
        good = "sha256=" + hmac.new(b"app-secret-teste", raw, hashlib.sha256).hexdigest()
        self.assertTrue(self.svc.signature_ok(raw, good))
        self.assertFalse(self.svc.signature_ok(raw, "sha256=deadbeef"))
        self.assertFalse(self.svc.signature_ok(raw, ""))

    def test_payload_texto_dry_run_e_resumo(self):
        results = self.svc.process_payload(
            payload("wamid.2", "Boa noite, quero reservar quarto para 2 pessoas"))
        self.assertEqual(len(results), 1)
        r = results[0]
        self.assertEqual(r["tipo"], "pedido_reserva_pendente")
        self.assertEqual(r["envio"]["modo"], "dry_run")   # sem token: não envia
        self.assertIn("inteligência artificial", r["envio"]["texto"])
        self.assertIn("Ação do dono", r["resumo_dono"])

    def test_dedupe_reentrega(self):
        p = payload("wamid.3", "Hello, breakfast please")
        self.assertEqual(len(self.svc.process_payload(p)), 1)
        self.assertEqual(len(self.svc.process_payload(p)), 0)  # mesma id: ignora

    def test_audio_payload(self):
        results = self.svc.process_payload(payload("wamid.4", "", mtype="audio"))
        self.assertEqual(results[0]["tipo"], "audio_sem_transcricao")
        self.assertEqual(results[0]["audio_media_id"], "media-123")

    def test_status_callback_ignorado(self):
        p = {"entry": [{"changes": [{"value": {
            "statuses": [{"id": "wamid.9", "status": "delivered"}]}}]}]}
        self.assertEqual(self.svc.process_payload(p), [])


if __name__ == "__main__":
    unittest.main(verbosity=2)
