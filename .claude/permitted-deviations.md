# Permitted deviations

Each granted by the user in chat, one case each. Rule · where · why · date.
A deviation not listed here is a bug.

- **P6 Every view is a django-vanilla-views class** · login, logout and password
  reset, and setting a password (`PasswordSet`, Stage 5's *Changed from plan*), in
  `project/users/views.py` subclass the `django.contrib.auth` class views as they are · they carry the
  auth flows Django already secures; rewriting them adds risk · 2026-12-05 (plan
  photos-v1, *Before Wave 1* 7)
