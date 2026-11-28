# Assistant de boîte mail — rapport de projet

## Mise à jour — 28 novembre 2026

Le correctif récent ferme le risque de double déclenchement concurrent dans l'outbox, empêche le journal HTTP d'enregistrer les termes de recherche, borne la taille des requêtes et évite qu'un callback tardif remplace un état « envoyé » par « échoué ». Les exports IA reconnaissent maintenant les variantes courantes de JSON du fournisseur et précisent qu'une question sur une offre relève d'un client. Le workflow de synchronisation segmente les résultats en lots de 100 maximum et ne déplace le curseur qu'à la fin du dernier lot; les lots précédents peuvent être rejoués grâce à la déduplication par identifiant Gmail.

Vérification locale du code: **19 tests réussis** le 28 novembre 2026. Tous les exports `.json` de n8n ont été analysés comme JSON valide. Aucun test de conteneur n'a pu être effectué pendant cette session: le moteur Docker n'était pas accessible (`dockerDesktopLinuxEngine`). Les workflows corrigés n'ont donc pas été réimportés ou exécutés dans n8n local. Aucun courriel n'a été envoyé.

Les mesures listées plus bas sont des résultats historiques du 25 novembre, pas une validation de ces dernières modifications. À faire: démarrer Docker Desktop, redémarrer l'application, importer/revérifier les exports locaux, assigner le gestionnaire d'erreurs, puis faire les mesures contrôlées du lot de 30 nouveaux messages, de l'IA et des callbacks Gmail. Toute réponse réelle doit être relue avant l'envoi.

## Installation depuis un dépôt vierge

1. Installer Docker Desktop et démarrer son moteur. Sur Windows, activer WSL 2 / Virtual Machine Platform si Docker le demande.
2. Cloner le dépôt privé puis ouvrir un terminal dans le dossier contenant `docker-compose.yml`.
3. Copier `.env.example` vers `.env`. Définir `APP_USERNAME`, un `APP_PASSWORD` d'au moins 12 caractères et une valeur aléatoire privée pour `N8N_WEBHOOK_SECRET`. Ne jamais publier `.env`.
4. Lancer `docker compose up --build -d`.
5. Ouvrir `http://localhost:8000` pour l'application et `http://localhost:5678` pour n8n. Créer le compte propriétaire n8n au premier démarrage.
6. Importer `n8n/gmail-incremental-sync.json`, choisir le credential Gmail dans le nœud Gmail et vérifier les en-têtes partagés dans les deux appels API. Autoriser uniquement une boîte de test. La configuration OAuth et les secrets restent dans les credentials n8n.
7. Importer `n8n/ai-classification.json` et `n8n/gmail-send-reply.json`. Choisir le credential Gmail dans le nœud de réponse, renseigner `AI_API_KEY` dans `.env`, puis recréer `app` et `n8n`. Activer les workflows après vérification des URLs et credentials.
8. `Email Assistant - workflow error reporting` est importé et publié. Il reste à le sélectionner comme gestionnaire d'erreurs dans les paramètres des workflows n8n.
9. Exécuter `python -m unittest discover -s tests -v` dans l'environnement Python du projet.

## Architecture

```text
Navigateur authentifié ──HTTP──> API Python ──> SQLite (volume Docker)
                                      ▲
                           secret partagé dans l'en-tête
                                      ▲
                          n8n local ──> Gmail de test
```

Le navigateur appelle uniquement l'API. L'API expose l'inbox, les fils, les résumés, les brouillons et les routes internes sécurisées. Pour envoyer, l'API crée un enregistrement idempotent, puis appelle le webhook n8n. n8n répond au message Gmail d'origine et rappelle l'API pour enregistrer le résultat. Les ports locaux sont liés à `127.0.0.1`. n8n et la base ont des volumes persistants séparés.

## Modèle de données

- `emails`: identifiant Gmail unique, identifiant de fil, expéditeur, objet, texte, date, destinataire, catégorie, priorité, résumé, action et statut.
- `drafts`: un brouillon modifiable par message, ton et dates de mise à jour.
- `replies`: réponse et clé d'idempotence uniques.
- `users` et `auth_sessions`: empreinte PBKDF2 du mot de passe et empreintes des jetons de session.
- `sync_runs` et `sync_state`: historique d'exécutions et curseur de synchronisation.
- `replies_outbox`: état durable de l'envoi, nombre de tentatives et identifiant du message Gmail retourné.

## Choix techniques

- Python standard library et SQLite gardent le prototype facile à lancer sans service de base externe.
- L'import de lots est transactionnel et les identifiants de message Gmail uniques rendent les réexécutions sans doublon.
- Le curseur de synchronisation est persisté par l'API; le workflow Gmail lit ce curseur, se chevauche d'une minute et limite les lots à 100 éléments.
- Les routes internes vérifient `X-Webhook-Secret` par comparaison constante. Les routes d'interface exigent une session.
- Les classifications IA sont validées contre une liste fermée et une priorité entière de 1 à 3. Une sortie invalide déclenche une seconde tentative, puis une classification « autre » avec action « À vérifier ».
- Les brouillons générés restent enregistrés et modifiables; la génération ne déclenche jamais l'envoi.

## Difficultés rencontrées et solutions

- Docker n'était pas dans le PATH et la fonctionnalité de virtualisation Windows était désactivée. Docker Desktop et WSL 2 ont ensuite été installés/activés.
- n8n refusait de démarrer quand sa clé de chiffrement persistée ne correspondait plus à la variable d'environnement. Garder le volume n8n et réutiliser la même clé résout ce problème.
- Le conteneur n8n ne peut pas résoudre l'hôte USTS `app:8000`. Le workflow doit être exécuté dans le n8n local du même réseau Docker Compose.
- Le workflow Gmail local a importé deux courriels de test, puis les exécutions ultérieures ont réussi sans nouvelle importation ni doublon. Le nombre total reste stable à 55 messages.
- Contrôle de l'interface n8n locale le 25 novembre: un seul workflow apparaît dans la liste, `Email Assistant - AI classification`, publié. L'aperçu indique 34 exécutions de production et 1 échec; les dix exécutions récentes visibles sont réussies. En parallèle, l'API backend rapporte une synchronisation réussie à 13:38:22 +01:00, avec 0 import et 0 doublon. Le libellé/la liste n8n et l'activité de synchronisation backend doivent être rapprochés; les exports Gmail, envoi et erreur restent disponibles dans le dépôt et l'envoi/gestion d'erreur doivent être vérifiés dans l'instance.

## Résultats mesurés

Mesures observées le 25 novembre 2026 sur l'instance locale Docker. Le lot de 30 est une mesure d'idempotence de l'API avec les 30 identifiants de démonstration existants; il ne mesure pas une lecture de 30 messages Gmail.

| Mesure | Résultat |
|---|---|
| Vérification Gmail après l'import initial de 2 messages | Exécutions n8n ultérieures réussies: 0 import, 0 doublon; nombre total stable à 55 |
| Dernier contrôle de statut de synchronisation (run 45) | Réussi à 13:58:25 +01:00; 0 import, 0 doublon; traitement API 6,557 ms. Passage sans nouveau message, donc ce n'est pas la mesure du lot de 30 |
| Traitement API d'un lot de 30 identifiants de démonstration existants (run 46) | 0 import, 30 doublons; durée serveur 6,714 ms; appel local complet 2,146 ms; curseur inchangé |
| Aperçu Gmail borné (pas de commit), filtre historique | Exactement 30 messages récupérés en 1,956 s le 25 novembre; la limite a été atteinte. Le curseur n'a pas avancé |
| Exécution de synchronisation complète, exécution n8n #65 | Réussie en 29,032 s le 25 novembre; 30 éléments Gmail et étapes de commit/classification exécutées. La boîte affiche 55 messages après l'exécution; ce test ne prouve pas l'import de 30 nouveaux messages |
| Sorties IA valides au premier essai sur 30 messages | À mesurer après configuration de `AI_API_KEY`; calcul = sorties valides au premier essai / 30 × 100 |
| Réimport du même message | Le test automatisé vérifie 1 import, puis 0 import et 1 doublon |
| Double envoi avec la même clé | Test de contrainte en base présent; le flux réel Gmail et sa reprise ne sont pas encore raccordés |

## Limites et améliorations

Le deuxième passage Gmail historique a été vérifié: zéro import et zéro doublon après l'import initial de deux messages. L'aperçu limité a récupéré 30 éléments en 1,956 s sans commit. L'exécution n8n #65 a ensuite exécuté le workflow complet avec 30 éléments et s'est terminée avec succès en 29,032 s; la boîte affiche 55 messages après l'exécution, donc ce n'est pas une preuve de 30 nouveaux imports. Le workflow `Email Assistant - approved Gmail reply` est publié avec le credential Gmail choisi, mais aucun envoi n'a été déclenché. Un brouillon de démonstration a été généré et enregistré pour un message fictif `camille@example.test`; il ne vérifie pas l'envoi n8n. `Email Assistant - workflow error reporting` est aussi publié, mais il reste à l'assigner comme gestionnaire d'erreurs. Le curseur fondé sur l'heure doit être remplacé par Gmail `historyId` avec récupération complète si le curseur expire. `AI_API_KEY` est vide dans le `.env` local; aucun taux d'exactitude IA sur le jeu de 30 messages n'est mesuré. Une reprise d'envoi n'est autorisée que si l'échec est confirmé; un délai réseau ambigu reste bloqué pour limiter le risque de doublon. L'authentification est un compte local unique et ne convient pas à un déploiement public.

## État des livrables

Présents: application web, API Python, SQLite, script de 30 messages fictifs, exports JSON d'import, classification, envoi, erreur et lot de démonstration, Compose, exemple d'environnement, tests unitaires et présent rapport. Le contrôle historique de synchronisation répétée et l'exécution n8n #65 du workflow complet ont réussi; cette dernière a traité 30 éléments en 29,032 s, mais ne prouve pas 30 nouveaux imports. Les workflows de réponse Gmail et de rapport d'erreurs sont publiés dans n8n local. Un brouillon de démonstration a été enregistré pour un message fictif, sans test d'envoi Gmail. Il reste à assigner le gestionnaire d'erreurs, configurer un fournisseur IA, mesurer la validité au premier essai sur 30 messages et vérifier une reprise outbox. Aucun courriel réel n'a été envoyé dans la démonstration.
