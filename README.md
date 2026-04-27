# Smart Share — Render Deployment (Persistent Storage)

## Why data was disappearing

Render's free tier uses an **ephemeral filesystem** — every time the service
restarts or redeploys, the disk is wiped. This deleted:
- `smartshare.db` (the SQLite database → all users, notes, assignments)
- `uploads/` (all uploaded files)

## The fix: Render Persistent Disk

`render.yaml` now declares a **1 GB persistent disk** mounted at `/var/data/`.
The database and uploaded files are stored there and survive restarts.

```yaml
disk:
  name: smartshare-data
  mountPath: /var/data
  sizeGB: 1
```

The app reads two environment variables (auto-set in render.yaml):
- `DATABASE_URL` = `sqlite:////var/data/smartshare.db`
- `UPLOAD_FOLDER` = `/var/data/uploads`

---

## Deploy to Render (step by step)

### 1. Push to GitHub
```bash
git add .
git commit -m "Fix: persistent storage for DB and uploads"
git push
```

### 2. Deploy via Blueprint (render.yaml)
1. Go to [render.com](https://render.com) → **New → Blueprint**
2. Connect your GitHub repo
3. Render reads `render.yaml` automatically — click **Apply**
4. The persistent disk is created automatically

### 3. First-time setup (after deploy)
Open the Render **Shell** tab for your service and run:
```bash
python -c "from app import app, db, User; 
app.app_context().push()
db.create_all()
if not User.query.filter_by(email='sol@college.com').first():
    u = User(name='Admin', email='sol@college.com', role='admin')
    u.set_password('pahadi09')
    from app import db
    db.session.add(u)
    db.session.commit()
    print('Admin created')
"
```
Or just restart the service — the app auto-creates tables and the admin on startup.

---

## Admin login
| Email           | Password  |
|-----------------|-----------|
| sol@college.com | pahadi09  |

---

## Local development
```bash
pip install -r requirements.txt
python app.py
# DB saved to ./smartshare.db, uploads to ./uploads/
```

---

## Storage layout on Render

```
/var/data/               ← persistent disk (survives restarts)
  smartshare.db          ← SQLite database (all users, notes, assignments)
  uploads/               ← uploaded note files
```

---

## Project structure
```
smart_share_light/
├── app.py               ← all routes, models, config
├── render.yaml          ← Render blueprint with persistent disk
├── requirements.txt
├── ai/                  ← AI study tools module
├── static/css/main.css  ← light white/beige design system
└── templates/           ← all Jinja2 HTML templates
```
