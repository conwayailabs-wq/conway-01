#!/usr/bin/env python3
"""Conway Hotel Agent — cérebro do agente WhatsApp/telefone de hotel.

Produto, não demo de palco: FAQ fechada por hotel (config JSON), deteção de
língua PT/EN/ES/FR/DE, pedido de reserva pendente (nunca confirma preço nem
disponibilidade), transferência humano/urgente e resumo estruturado para o
dono aprovar. Sem dependências externas (stdlib apenas).

Regras duras:
- Primeira resposta diz que é IA, na língua do cliente (AI Act art. 50).
- Só responde com FAQ aprovada; o que não sabe vira recado para a receção.
- Nunca pede cartão, nunca confirma preço/disponibilidade sem PMS.
- Emergência médica/segurança: 112 + pessoa de serviço.
"""
from __future__ import annotations

import json
import re
import unicodedata
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

LANGS = ("pt", "en", "es", "fr", "de")

# ---------------------------------------------------------------- língua
_STOP = {
    "pt": "boa noite bom dia obrigado obrigada quero reservar quarto pessoas pequeno almoco estacionamento cao rececao preco disponibilidade chegada saida ajuda",
    "en": "hello good evening please thank thanks want book room guests breakfast parking dog reception price availability arrival departure help",
    "es": "hola buenas noches gracias quiero reservar habitacion personas desayuno aparcamiento perro recepcion precio disponibilidad llegada salida ayuda",
    "fr": "bonjour bonsoir merci veux reserver chambre personnes petit dejeuner parking chien reception prix disponibilite arrivee depart aide",
    "de": "hallo guten abend danke moechte buchen zimmer personen fruehstueck parkplatz hund rezeption preis verfuegbarkeit ankunft abreise hilfe",
}
_STOP_SETS = {k: set(v.split()) for k, v in _STOP.items()}


def _fold(text: str) -> str:
    """minúsculas sem acentos, para comparar sem depender da grafia."""
    nfkd = unicodedata.normalize("NFKD", text.lower())
    return "".join(c for c in nfkd if not unicodedata.combining(c))


def detect_lang(text: str, default: str = "pt") -> str:
    words = set(re.findall(r"[a-z]+", _fold(text)))
    scores = {lang: len(words & stops) for lang, stops in _STOP_SETS.items()}
    best = max(scores, key=lambda k: scores[k])
    return best if scores[best] > 0 else default


# ---------------------------------------------------------------- textos base
GREET = {
    "pt": "Boa noite, {hotel}. Sou o assistente de inteligência artificial do hotel e atendo fora do horário da receção. Como posso ajudar?",
    "en": "Good evening, {hotel}. I'm the hotel's AI assistant answering outside reception hours. How can I help?",
    "es": "Buenas noches, {hotel}. Soy el asistente de inteligencia artificial del hotel y atiendo fuera del horario de recepción. ¿En qué puedo ayudarle?",
    "fr": "Bonsoir, {hotel}. Je suis l'assistant d'intelligence artificielle de l'hôtel et je réponds en dehors des heures de réception. Comment puis-je aider ?",
    "de": "Guten Abend, {hotel}. Ich bin der KI-Assistent des Hotels und antworte außerhalb der Rezeptionszeiten. Wie kann ich helfen?",
}
BOOKING_REPLY = {
    "pt": "Registo o pedido e a receção confirma disponibilidade e preço. Datas, número de pessoas, tipo de quarto, nome e contacto?",
    "en": "I'll register the request and reception confirms availability and price. Dates, number of guests, room type, name and contact?",
    "es": "Registro la solicitud y recepción confirma disponibilidad y precio. ¿Fechas, número de personas, habitación, nombre y contacto?",
    "fr": "J'enregistre la demande et la réception confirme disponibilité et prix. Dates, nombre de personnes, chambre, nom et contact ?",
    "de": "Ich registriere die Anfrage und die Rezeption bestätigt Verfügbarkeit und Preis. Daten, Personenzahl, Zimmer, Name und Kontakt?",
}
HUMAN_REPLY = {
    "pt": "Claro, passo já para uma pessoa da receção.",
    "en": "Of course, putting you through to a person at reception now.",
    "es": "Claro, le paso ahora con una persona de recepción.",
    "fr": "Bien sûr, je vous passe une personne de la réception.",
    "de": "Natürlich, ich verbinde Sie jetzt mit einer Person an der Rezeption.",
}
URGENT_REPLY = {
    "pt": "Vou avisar já a pessoa de serviço. Emergência médica ou de segurança: ligue 112.",
    "en": "Alerting the person on duty now. Medical or safety emergency: call 112.",
    "es": "Aviso ahora a la persona de guardia. Emergencia médica o de seguridad: llame al 112.",
    "fr": "J'alerte la personne de service maintenant. Urgence médicale ou de sécurité : appelez le 112.",
    "de": "Ich alarmiere jetzt die diensthabende Person. Medizinischer Notfall: rufen Sie 112 an.",
}
UNKNOWN_REPLY = {
    "pt": "Não tenho isso na informação aprovada do hotel; deixo recado para a receção responder.",
    "en": "I don't have that in the hotel's approved information; I'll leave a note for reception to reply.",
    "es": "No tengo eso en la información aprobada del hotel; dejo nota para que recepción responda.",
    "fr": "Je n'ai pas cela dans les informations approuvées de l'hôtel ; je laisse un message à la réception.",
    "de": "Das steht nicht in den freigegebenen Hotelinformationen; ich hinterlasse eine Nachricht für die Rezeption.",
}
AUDIO_REPLY = {
    "pt": "Recebi a sua nota de voz. Neste momento a transcrição não está ativa; pode escrever a mensagem, por favor? Fica registado para a receção.",
    "en": "I received your voice note. Transcription isn't active right now; could you type the message, please? It's logged for reception.",
    "es": "Recibí su nota de voz. La transcripción no está activa ahora; ¿puede escribir el mensaje, por favor? Queda registrado para recepción.",
    "fr": "J'ai reçu votre note vocale. La transcription n'est pas active ; pouvez-vous écrire le message, s'il vous plaît ? C'est noté pour la réception.",
    "de": "Ich habe Ihre Sprachnachricht erhalten. Die Transkription ist gerade nicht aktiv; können Sie die Nachricht bitte schreiben? Sie ist für die Rezeption notiert.",
}

FAQ_KEYS = [
    ("checkin", r"check.?in|chegad|entrada|llegada|arrival|arrivee|ankunft"),
    ("checkout", r"check.?out|saida|salida|departure|depart|abreise"),
    ("breakfast", r"pequeno|breakfast|desayuno|dejeuner|fruehstueck|fruhstuck|almoco"),
    ("parking", r"estacion|parking|aparc|parkplatz|carro|voiture|auto\b|car\b"),
    ("wifi", r"wi.?fi|internet|wlan"),
    ("pets", r"cao|dog|perro|chien|hund|animal|pet|mascota|haustier"),
    ("location", r"onde|where|donde|ou se|adresse|morada|address|direccion|wo ist|localiza"),
    ("restaurant", r"restaurante|restaurant|restaurante|jantar|dinner|cena|diner|abendessen"),
]
HUMAN = re.compile(r"humano|human|falar com|talk to|real person|hablar con|parler (a|avec)|vraie personne|sprechen mit|mit einem menschen|mit einer person|rececao|reception|rezeption", re.I)
URGENT = re.compile(r"urgent|emerg|fechado fora|locked out|encerrado|enferme|medico|medical|112|feu|brand|incendio|fogo|fire|notfall|hilfe dringend", re.I)
BOOK = re.compile(r"reserva|book|reservar|reserver|buchen|quarto|room|habitacion|chambre|zimmer|noites|nights|noches|nuits|nachte", re.I)
GUESTS = re.compile(r"(\d+)\s*(pessoas|people|guests|personas|personnes|personen|adultos|adults)", re.I)
DATES = re.compile(r"\b(\d{1,2})[/\-\s](\d{1,2})(?:[/\-\s](\d{2,4}))?\b|\b(\d{1,2})\s*(?:a|to|al|au|bis)\s*(\d{1,2})\b", re.I)


@dataclass
class HotelConfig:
    name: str
    faq: dict = field(default_factory=dict)          # chave -> {lang: resposta}
    default_lang: str = "pt"
    on_duty_name: str = ""
    kill_switch: bool = False                        # True = agente desligado

    @classmethod
    def from_json(cls, path: str | Path) -> "HotelConfig":
        data = json.loads(Path(path).read_text(encoding="utf-8"))
        return cls(
            name=data["name"],
            faq=data.get("faq", {}),
            default_lang=data.get("default_lang", "pt"),
            on_duty_name=data.get("on_duty_name", ""),
            kill_switch=bool(data.get("kill_switch", False)),
        )


def _mask_phone(wa_id: str) -> str:
    digits = re.sub(r"\D", "", wa_id or "")
    if len(digits) <= 6:
        return digits or "desconhecido"
    return digits[:3] + "***" + digits[-3:]


def handle_message(config: HotelConfig, channel: str, text: str,
                   sender: str = "", message_id: str = "",
                   is_audio: bool = False) -> dict:
    """Uma mensagem do cliente -> resposta + resumo para o dono aprovar."""
    lang = detect_lang(text, config.default_lang) if text else config.default_lang
    folded = _fold(text or "")
    out = {
        "hotel": config.name,
        "canal": channel,
        "lingua": lang,
        "saudacao_ia": GREET[lang].format(hotel=config.name),
        "preco_confirmado": False,
        "disponibilidade_confirmada": False,
        "cliente": _mask_phone(sender),
        "message_id": message_id,
        "mensagem_cliente": text or "",
        "ts": datetime.now(timezone.utc).isoformat(),
    }
    if config.kill_switch:
        out.update(tipo="desligado", estado="kill_switch", resposta="")
    elif is_audio and not text:
        out.update(tipo="audio_sem_transcricao", estado="recado_rececao",
                   resposta=AUDIO_REPLY[lang])
    elif URGENT.search(folded):
        out.update(tipo="urgente", estado="transferir_humano_ou_112",
                   urgente=True, resposta=URGENT_REPLY[lang])
    elif HUMAN.search(folded):
        out.update(tipo="humano", estado="transferir_humano",
                   resposta=HUMAN_REPLY[lang])
    elif BOOK.search(folded):
        guests = GUESTS.search(folded)
        out.update(
            tipo="pedido_reserva_pendente",
            estado="aguarda_aprovacao_humana",
            recolher=["datas", "pessoas", "quarto", "nome", "contacto"],
            pessoas=int(guests.group(1)) if guests else None,
            datas_mencionadas=bool(DATES.search(folded)),
            resposta=BOOKING_REPLY[lang],
        )
    else:
        hits = []
        for key, pattern in FAQ_KEYS:
            if re.search(pattern, folded):
                answers = config.faq.get(key, {})
                answer = answers.get(lang) or answers.get("en") or answers.get("pt")
                if answer:
                    hits.append(answer)
        if hits:
            out.update(tipo="faq", estado="respondido_faq", resposta=" ".join(hits))
        else:
            out.update(tipo="desconhecido", estado="recado_rececao",
                       resposta=UNKNOWN_REPLY[lang])
    out["resumo_dono"] = owner_summary(out)
    return out


def owner_summary(result: dict) -> str:
    """Resumo curto em PT para o Muse/painel do dono aprovar."""
    lines = [
        f"[{result['hotel']}] {result['canal']} · língua {result['lingua'].upper()} · cliente {result['cliente']}",
        f"Tipo: {result['tipo']} · Estado: {result['estado']}",
    ]
    if result.get("mensagem_cliente"):
        lines.append(f"Cliente: {result['mensagem_cliente'][:240]}")
    if result["tipo"] == "pedido_reserva_pendente":
        lines.append("Ação do dono: confirmar disponibilidade e preço (agente não confirmou nada).")
    elif result["tipo"] == "urgente":
        lines.append("Ação do dono: URGENTE — contactar já; emergência = 112.")
    elif result["tipo"] == "humano":
        lines.append("Ação do dono: cliente pediu pessoa.")
    elif result["estado"] == "recado_rececao":
        lines.append("Ação do dono: responder ao recado (fora da FAQ aprovada).")
    else:
        lines.append("Ação do dono: nenhuma, respondido pela FAQ aprovada.")
    return "\n".join(lines)
