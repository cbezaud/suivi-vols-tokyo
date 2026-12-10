# Suivi des prix : Paris / Genève → Tokyo (Toussaint 2027)

Chaque jour, un robot GitHub relève sur Google Flights (via SerpApi) le meilleur prix aller-retour vers Tokyo (Haneda ou Narita). Il le fait pour **2 adultes**, avec **1 escale maximum**, au départ de **Paris (CDG/ORY)** et de **Genève (GVA)**, pour deux couples de dates :

- aller le **sam. 23 oct. 2027**, retour le **dim. 7 nov.** ;
- aller le **dim. 24 oct.**, retour le **sam. 6 nov.**

(La rentrée est le lundi 8 novembre. Ces dates sont les mêmes dans les zones A, B et C.)

- **Historique** : `data/prices.csv`, une ligne par jour, par départ et par couple de dates.
- **Tableau de bord** : `docs/index.html`, publié par GitHub Pages.
- **Emails** :
  - un email de démarrage ;
  - un email d'alerte quand le prix passe sous le seuil, atteint un nouveau plus bas, ou baisse de 8 % ou plus en 7 jours ;
  - un récapitulatif chaque lundi.

Tous les réglages (seuil, dates, escales, etc.) sont dans `config.json`.

> Le jeune de 16 ans compte comme un **adulte** pour les compagnies aériennes (dès 12 ans). Les prix affichés sont par personne, avec le total pour 2.

## Installation (une fois, environ 15 minutes)

### 1. Clé SerpApi (gratuite)
Crée un compte sur https://serpapi.com : l'offre gratuite donne 250 recherches par mois. Le suivi en fait 4 par jour (2 départs × 2 couples de dates), soit environ 120 par mois. Récupère ta clé API.

### 2. Mot de passe d'application Gmail (pour envoyer les emails)
Il faut que la validation en deux étapes soit activée sur ton compte Google. Ensuite, va sur https://myaccount.google.com/apppasswords, crée un mot de passe d'application nommé « suivi vols » et copie les 16 caractères.

### 3. Dépôt GitHub
1. Crée un dépôt sur GitHub, par exemple `suivi-vols-tokyo`. Il doit être **public** pour que GitHub Pages soit gratuit. Il ne contiendra que des prix : tes identifiants restent dans les secrets.
2. Envoie-y tous les fichiers de ce dossier, y compris `.github/`.
3. **Settings → Secrets and variables → Actions → New repository secret**, puis ajoute :

   | Secret | Valeur |
   |---|---|
   | `SERPAPI_KEY` | ta clé SerpApi |
   | `SMTP_HOST` | `smtp.gmail.com` |
   | `SMTP_PORT` | `465` |
   | `SMTP_USER` | ton adresse Gmail |
   | `SMTP_PASSWORD` | le mot de passe d'application (16 caractères) |
   | `EMAIL_TO` | la ou les adresses qui reçoivent les alertes, séparées par des virgules |

4. **Settings → Pages** : choisis Source « Deploy from a branch », branche `main`, dossier `/docs`. L'adresse du tableau de bord s'affiche, du type `https://<ton-pseudo>.github.io/suivi-vols-tokyo/`.
5. (Facultatif) Dans **Secrets and variables → Actions → onglet Variables**, crée `DASHBOARD_URL` avec cette adresse : le lien apparaîtra dans les emails.
6. **Actions → Relevé quotidien des prix → Run workflow** lance un premier relevé tout de suite. Tu dois recevoir l'email « suivi démarré ».

Ensuite, le relevé tourne tout seul chaque matin vers 7 h (heure de Paris).

## Tester en local sans clé

```bash
DATA_DIR=/tmp/test-vols python3 tracker.py --mock --no-email
```

## Bon à savoir
- Google Flights ne propose des prix qu'environ 11 mois à l'avance. Les premiers jours, certaines compagnies n'auront peut-être pas encore ouvert leurs ventes pour fin octobre 2027. Les prix vont s'étoffer au fil des semaines.
- Si une recherche échoue, les autres continuent. Si toutes échouent, tu reçois un email « erreur de relevé ».
- Pour suivre d'autres dates, ajoute un couple dans `date_pairs`. Garde le total (départs × couples × 30 jours) sous 250 recherches par mois.
