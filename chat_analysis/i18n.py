"""User-facing text of the generated report, per report language. Code stays in English; the report does not."""

LABELS = {
    "fr": {
        "language_name": "French",
        "quote_open": "«", "quote_close": "»",
        "quote_example": "« texte exact » (Léa, 15/03/2024)",
        "default_title": "Analyse de la conversation",
        "header": "*Conversation du {start} au {end} · {messages} messages · participants : {participants}.*  ",
        "generated": "*Analyse générée le {date} avec {reading} (lecture) et {writing} (rédaction).*",
        "limits": "> **Limites.** {text}",
        "limit_base": ("L'analyse ne voit que l'écrit et les médias exportés : ni les appels, ni les réactions "
                       "(émojis posés sur un message), ni ce qui s'est dit en face à face."),
        "limit_missing": "Médias absents de l'export : {n}.",
        "limit_deleted": "Messages supprimés, au contenu inconnu : {n}.",
        "limit_cap": "L'export WhatsApp est limité à environ 40 000 messages : le début de la conversation manque peut-être.",
        "limit_messages": ("Pour limiter le coût, seuls les {kept} derniers messages sur {total} sont analysés, "
                           "du {start} au {end}."),
        "limit_media": "Pour limiter le coût, {analysed} médias sur {total} ont été analysés (les plus récents).",
        "limit_videos": "Les vidéos ({n}) ne sont pas analysées.",
        "annex_numbers": "## Annexe A. Les chiffres",
        "annex_quotes": "## Annexe B. Vérification des citations",
        "quotes_summary": ("{checked} citations vérifiées automatiquement dans la conversation, {missing} introuvables "
                           "(marquées ⚠ dans le texte : reformulées ou inventées par le modèle)."),
        "stats_intro": "Du {start} au {end} : {messages} messages, {days} jours actifs, {sessions} échanges distincts.",
        "col_participant": "Participant",
        "cols": {
            "messages": "Messages", "message_share_pct": "% msgs", "words_per_message": "Mots/msg",
            "voice_notes": "Vocaux", "voice_minutes": "Min vocal", "photos": "Photos", "questions": "Questions",
            "restart_share_pct": "% relances", "last_word_pct": "% dernier mot",
            "median_reply_min": "Réponse médiane (min)", "mean_reply_min": "Réponse moyenne (min)", "night_pct": "% nuit", "deleted": "Supprimés",
        },
        "silences": "Plus longs silences : ",
        "silence_item": "{days} j (du {start} au {end}, repris par {by})",
        "per_month": "Messages par mois :",
        "reply_per_month": "Temps de réponse médian par mois (minutes) :",
        "mean_reply_per_month": "Temps de réponse moyen par mois (minutes) :",
        "month": "Mois",
        "who_replies": "Qui répond à qui (nombre de réponses, ligne = qui répond) :",
    },
    "en": {
        "language_name": "English",
        "quote_open": "“", "quote_close": "”",
        "quote_example": "“exact text” (Lea, 2024-03-15)",
        "default_title": "Conversation analysis",
        "header": "*Conversation from {start} to {end} · {messages} messages · participants: {participants}.*  ",
        "generated": "*Generated on {date} with {reading} (reading) and {writing} (writing).*",
        "limits": "> **Limits.** {text}",
        "limit_base": ("The analysis only sees written messages and exported media: no calls, no reactions, "
                       "nothing said face to face."),
        "limit_missing": "{n} media files were not included in the export.",
        "limit_deleted": "{n} messages were deleted and their content is unknown.",
        "limit_cap": "WhatsApp exports are capped at about 40,000 messages: the start of the chat may be missing.",
        "limit_messages": "To keep the cost down, only the last {kept} of {total} messages are analysed, from {start} to {end}.",
        "limit_media": "To keep the cost down, {analysed} of {total} media were analysed (the most recent ones).",
        "limit_videos": "Videos ({n}) are not analysed.",
        "annex_numbers": "## Appendix A. Numbers",
        "annex_quotes": "## Appendix B. Quote check",
        "quotes_summary": "{checked} quotes checked against the chat, {missing} not found (marked ⚠ in the text).",
        "stats_intro": "From {start} to {end}: {messages} messages, {days} active days, {sessions} separate exchanges.",
        "col_participant": "Participant",
        "cols": {
            "messages": "Messages", "message_share_pct": "% msgs", "words_per_message": "Words/msg",
            "voice_notes": "Voice", "voice_minutes": "Voice min", "photos": "Photos", "questions": "Questions",
            "restart_share_pct": "% restarts", "last_word_pct": "% last word",
            "median_reply_min": "Median reply (min)", "mean_reply_min": "Mean reply (min)", "night_pct": "% night", "deleted": "Deleted",
        },
        "silences": "Longest silences: ",
        "silence_item": "{days} d ({start} to {end}, broken by {by})",
        "per_month": "Messages per month:",
        "reply_per_month": "Median reply time per month (minutes):",
        "mean_reply_per_month": "Mean reply time per month (minutes):",
        "month": "Month",
        "who_replies": "Who replies to whom (number of replies, row = who replies):",
    },
}


def labels(lang: str) -> dict:
    return LABELS.get(lang, LABELS["fr"])
