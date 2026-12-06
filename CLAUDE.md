# family_photos

Private family photo archive, Django. Conventions follow `D:\web\keeping_project`
(`.claude/project.md` there): uv only, TDD, ruff, one service = a dataclass with one
classmethod entry point, *Avoid None* (a nullable column only where empty is a real
state: `Photo.year`, `Photo.place`, `Photo.hidden_at`, `Photo.shown_at`, `Invite.accepted_by`, `Invite.revoked_at`,
`User.email`, `User.person`, `LoginLink.used_at`, `Revision.author`, `Comment.edited_at`), no inline `style=""`, no
HTML in Python, query count does not grow with the data.

## Commands

```
bash .claude/scripts/check.sh      # ruff, suite, hook tests, family-data check
uv run pytest -n auto
```

## Rules here

- UI text is an English msgid (`{% translate %}`, `gettext`), translated in
  `project/locale/lt/LC_MESSAGES/django.po`; Lithuanian is the default language.
  Add a new entry by hand (`makemessages` rewrites the catalog), then
  `cd project && uv run python ../manage.py compilemessages -l lt`. Tests assert the
  Lithuanian literal.
- Every media file goes through `photos:media`, which checks login and publishing.
  Never serve `MEDIA_ROOT` directly.
- Photos imported from the scanner start unpublished; only staff publish.
- Styling: plain CSS in `project/static/css/` (custom properties, native nesting,
  cascade layers; no Sass, npm or build step). Colours, faces and sizes only in
  `tokens.css` (a test fails on any px/rem/em elsewhere but a `@media` width; use the
  `--text-*`/`--space-*` scales, add a named token for a new dimension); the
  gallery's look lives in `gallery/` so a direction can replace it alone (its sizes
  sit in tokens.css's gallery section). No mono font anywhere.
- Commit only when asked; no `Co-Authored-By` or other attribution lines.
