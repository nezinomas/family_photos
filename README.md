# Family photos

A private, invite-only archive of scanned family photos. Relatives log in, flip a
photo over to see its scanned back, and add the year, people, place and the
transcribed writing. UI in Lithuanian (English msgids, `project/locale/lt`).

Stack mirrors `keeping`: Python 3.13, Django 6, `uv`, pytest, ruff, plain CSS, `.conf`
settings. MySQL/MariaDB in production, SQLite is fine locally.

## Apps

- `project/users`: the User model, login, invites (`/pakvietimai/`, staff only;
  a link works once, for `INVITE_VALID_DAYS`).
- `project/photos`: Batch, Photo, Person, Place, Comment; the gallery (`/`), the
  photo page (`/nuotrauka/<n>/`), the review pages (`/perziura/`, staff only), the
  archive import, and `/media/…`, which checks the login before any file is sent.

Staff (`is_staff`) see unpublished photos, review batches and make invites. There is
no Django admin site; the first administrator is made with `createadmin`.

## Getting started

```
git clone https://github.com/nezinomas/family_photos.git
cd family_photos
cp .conf___TEMPLATE .conf          # fill in [django] and [database]
uv sync                            # a server: uv sync --no-dev --extra production
git config core.hooksPath .githooks   # commit and push refuse family data; ruff on commit
uv run python manage.py migrate
uv run python manage.py createadmin <username>   # once, on an empty database
```

Tests and lint: `bash .claude/scripts/check.sh` (ruff, the suite, the hook tests and
the family-data check). The suite runs on sqlite; set `DB_HOST` (and `DB_USER`,
`DB_PASSWORD`) to run it on MariaDB, as GitHub Actions does on every push.

## Importing scans

The scanner tool (`old-photos-scanner`) writes `OldPhotosArchive/` with
`manifest.csv`, `photos/0001_front.jpg`, `photos/0001_back.jpg` and
`raw/batch_0001/…`. Either:

- `uv run python manage.py import_archive /path/to/OldPhotosArchive`, or
- zip the folder and upload it on `/perziura/`. Only `manifest.csv`, `photos/`
  and the batch previews are read; the full-bed scans (`raw/*.png`) are skipped.

Numbers already imported are skipped, so the same growing archive (or a zip of
`manifest.csv` plus the new photos) can be imported after every session. Each
photo keeps its original file and gets a 1600 px and a 480 px JPEG. New photos
are hidden until staff publish them on the batch page. The manifest's `year`
column is read (`1955`, `apie 1955`, `1950-1955`, `1950-ieji`); text it cannot
read goes into the photo's notes.

On a Windows console with a non-UTF-8 code page set `PYTHONUTF8=1` before
running the command, or its Lithuanian summary line fails to print.

## Deploy (own server)

`DJANGO_SETTINGS_MODULE = "project.config.settings.production"` in `.conf`, run
with gunicorn behind nginx. Media must never be served by nginx directly: Django
checks the login and hands the file to nginx through an internal location
(`MEDIA_ACCEL_PREFIX`):

```nginx
location /static/ { alias /srv/family_photos/staticfiles/; }

location /protected-media/ {
    internal;
    alias /srv/family_photos/media/;   # MEDIA_ROOT
}

location / {
    proxy_pass http://127.0.0.1:8000;
    proxy_set_header Host $host;
    proxy_set_header X-Forwarded-Proto $scheme;
    client_max_body_size 2g;           # archive zip uploads
}
```

Limits, image sizes, link lifetimes and gallery page sizes are set in `.conf`'s
optional `[options]` table (every key and its default in `.conf___TEMPLATE`).
`client_max_body_size` must stay at least `archive_max_mb` and `upload_max_total_mb`.

A server error (a 500) is written to `LOG_FILE` and mailed through `[email]` to the
addresses in its `admins` list; production does not start without one.

Do not add a `location /media/` block. Back up both the database and `MEDIA_ROOT`.

## Styling

Plain CSS, no build step: `project/static/css/main.css` imports each file into a
cascade layer (`tokens, base, components, gallery, pages`). `tokens.css` holds
every colour, face and size; `gallery/` is the gallery's own look. Manrope is
self-hosted under `project/static/fonts/` (the CSP allows fonts from the site only).

## Privacy

This repository holds only code. Photos, the scanner's `manifest.csv`, names of
people and places, the database and `.conf` live outside it (`MEDIA_ROOT`, the
database server) and are ignored by `.gitignore`. Test data is made up.

## License

MIT, see [LICENSE](LICENSE).
