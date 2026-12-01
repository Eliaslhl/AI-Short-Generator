# Sauvegarde — base de données & médias

Contexte : audit préproduction [P1-10](PREPRODUCTION_AUDIT.md) — aucune stratégie de
sauvegarde n'était documentée avant ce fichier. Deux choses à protéger séparément :
la base Postgres (comptes, quotas, jobs) et les fichiers générés (`data/clips/`,
`data/videos/`, `data/broll/`).

## 1. Base de données (Postgres)

### Option recommandée : activer les backups automatiques Railway
Railway propose des sauvegardes automatiques/PITR sur les plans payants pour les
addons Postgres. **À vérifier/activer manuellement dans le dashboard Railway** →
service Postgres → onglet *Backups*. Ce n'est pas visible ni configurable depuis
le repo — c'est le point le plus important de ce document : si ce n'est pas activé,
rien d'autre ci-dessous ne remplace un vrai PITR géré par Railway.

### Sauvegarde manuelle / complémentaire (pg_dump)
`DATABASE_URL` est au format asyncpg (`postgresql+asyncpg://...`) pour l'app ;
`pg_dump`/`psql` veulent un DSN standard. Retire `+asyncpg` :

```bash
# À exécuter depuis un poste avec accès réseau à la base (ou via `railway run`)
export PG_URL="$(echo "$DATABASE_URL" | sed 's/+asyncpg//')"
pg_dump "$PG_URL" --format=custom --file="backup_$(date +%Y%m%d_%H%M%S).dump"
```

Avec la CLI Railway (récupère automatiquement les credentials du service lié) :

```bash
railway link   # une fois, sélectionner le bon projet/service
railway run -- pg_dump "$DATABASE_URL" --format=custom --file=backup.dump
```

### Restauration

```bash
pg_restore --clean --if-exists --no-owner --dbname="$PG_URL" backup.dump
```

Teste la restauration sur une base Postgres locale/jetable avant d'en avoir
réellement besoin — une sauvegarde jamais restaurée n'est qu'une hypothèse.

### Planification
Un `pg_dump` manuel ne remplace pas un vrai PITR, mais peut tourner en périodique
(cron système, GitHub Actions scheduled, ou Railway Cron Job séparé) en complément,
avec upload vers un stockage externe (S3/B2/R2 — ne jamais laisser le seul exemplaire
sur la même infra que la base). Garder au minimum 7 jours de rétention.

## 2. Médias (`data/clips/`, `data/videos/`, `data/broll/`)

### Pré-requis : confirmer le volume persistant Railway
Le filesystem Railway est **éphémère par défaut** (redémarrage/redeploy = perte des
fichiers). Un volume persistant doit être attaché au service qui écrit dans
`DATA_DIR` — **à vérifier dans le dashboard Railway** (Settings → Volumes). Sans ça,
il n'y a rien à sauvegarder : les fichiers ne survivent déjà pas à un simple redeploy.

### Ce qui a vraiment besoin d'être sauvegardé
- `data/videos/` (sources téléchargées) : non — supprimé immédiatement après chaque
  job (voir audit P1-3), rien de durable à sauvegarder ici.
- `data/clips/<job_id>/` : oui, tant que `clips_retention_days` (90 jours par défaut,
  voir `backend/config.py`) ne les a pas purgés — c'est la seule sortie que
  l'utilisateur peut vouloir retélécharger après une perte du volume.

### Stratégie simple (rclone vers stockage S3-compatible)
```bash
# Exemple avec Backblaze B2 / Cloudflare R2 (gratuit ou quasi, coûts de sortie faibles)
rclone sync /app/data/clips remote:ai-shorts-backups/clips --max-age 90d
```
À planifier quotidiennement (cron système sur le service, ou Railway Cron Job) une
fois `rclone` configuré avec les credentials du bucket cible.

### Alternative acceptée si le volume persistant est confirmé
Si Railway confirme un volume persistant *et* que le produit accepte qu'une perte de
volume (rare, mais possible) fasse perdre au plus `clips_retention_days` de clips
déjà livrés à l'utilisateur (regénérables en relançant un nouveau job), la sauvegarde
médias peut être explicitement traitée comme un risque accepté plutôt qu'une copie
externe — mais ce doit être une décision consciente, pas un oubli.

## 3. Ce qui n'a pas besoin de sauvegarde
- Redis (file RQ) : état de jobs en cours uniquement, perte tolérable — un job en
  échec après redémarrage peut être relancé par l'utilisateur (quota déjà protégé
  contre le double remboursement, voir P0-2).
- `data/tmp/` (workspace de traitement) : purement transitoire.

## 4. Checklist de mise en route
- [ ] Confirmer/activer les backups automatiques Postgres dans le dashboard Railway
- [ ] Confirmer qu'un volume persistant est attaché pour `DATA_DIR`
- [ ] Faire un `pg_dump` manuel une fois et vérifier qu'il restaure correctement
- [ ] Décider explicitement : copie externe des clips, ou risque accepté (§2)
- [ ] Documenter qui a accès aux credentials de restauration (pas seulement où)
