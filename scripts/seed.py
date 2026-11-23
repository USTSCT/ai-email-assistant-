"""Insert fictional demo messages through the app's shared database schema."""
import os
import sqlite3
from datetime import datetime, timedelta, timezone

db = os.environ.get("DATABASE_PATH", "mail-assistant.sqlite3")
os.makedirs(os.path.dirname(db) or ".", exist_ok=True)
conn = sqlite3.connect(db)
conn.execute("""CREATE TABLE IF NOT EXISTS emails (
 id INTEGER PRIMARY KEY, gmail_message_id TEXT NOT NULL UNIQUE, thread_id TEXT NOT NULL,
 sender TEXT NOT NULL, subject TEXT NOT NULL, body TEXT NOT NULL, received_at TEXT NOT NULL,
 category TEXT NOT NULL DEFAULT 'autre', priority INTEGER NOT NULL DEFAULT 2,
 summary TEXT NOT NULL DEFAULT '', action TEXT NOT NULL DEFAULT '', status TEXT NOT NULL DEFAULT 'to_process'
)""")
people = ["Camille Martin <camille@example.test>", "Alex Bernard <alex@example.test>", "Support Acme <support@example.test>", "Nora Petit <nora@example.test>", "Facturation <billing@example.test>"]
subjects = ["Question sur votre offre", "Facture de novembre", "Disponibilités pour un rendez-vous", "Votre résumé hebdomadaire", "Demande de suivi", "Confirmation de commande"]
categories = ["client", "facture", "rendez-vous", "newsletter", "autre"]
now = datetime.now(timezone.utc)
for i in range(30):
    category = categories[i % len(categories)]
    subj = subjects[i % len(subjects)]
    received = (now - timedelta(hours=i * 3, minutes=7 * i)).isoformat()
    conn.execute("""INSERT OR IGNORE INTO emails
      (gmail_message_id,thread_id,sender,subject,body,received_at,category,priority,summary,action,status)
      VALUES (?,?,?,?,?,?,?,?,?,?,?)""",
      (f"demo-message-{i+1:03}", f"demo-thread-{i+1:03}", people[i % len(people)], subj,
       f"Bonjour, ceci est un message fictif numéro {i+1}. Je vous contacte au sujet de : {subj.lower()}. Merci de me répondre quand vous le pourrez.",
       received, category, 1 if i % 7 == 0 else (2 if i % 3 == 0 else 3),
       f"Message de démonstration classé {category}.", "Répondre au message" if category in ("client", "facture", "rendez-vous") else "Vérifier si une action est nécessaire",
       "to_process" if i % 4 else "draft_ready"))
conn.commit()
conn.close()
print("Inserted demo messages (existing IDs were left unchanged).")
