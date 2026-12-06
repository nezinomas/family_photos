# Photos

A private archive of one family's scanned prints: members look through them, say
who and where, and talk about them; administrators bring the scans in and decide
what members see. These words are used as written in code, tests and plans.

## Language

### The archive

**Photo**: one print, a front and an optional back, numbered `0001` upwards.
_Avoid_: image, picture, item

**Archive number**: a photo's four-digit number: the scanner archive's, or from 9001
up for an upload.
_Avoid_: id, index

**Batch**: the photos brought in together: one archive import, or the members'
uploads (one batch, "Narių įkeltos").
_Avoid_: album, import, set

**Upload**: a photo a member added through the site, not from the scanner.
_Avoid_: submission

### What a photo says

**Person**: someone who appears in photos; a name only.
_Avoid_: people (for one), face, contact

**Tag**: a person on a photo, with an optional **position note** ("second from
the left").
_Avoid_: label, mark

**Collection**: a named set of photos any member gives, shared across photos
("classmates"); not a person.
_Avoid_: tag, label, album

**Place**: where a photo was taken.
_Avoid_: location

**Description**: free text about what a photo shows.
_Avoid_: caption, notes, transcription

**Year**: when a photo was taken, with a **precision**; a photo with none is
**undated**.
_Avoid_: date

**Revision**: one saved change to a photo's details.
_Avoid_: edit, version

### Who sees what

**Published**: an administrator has released the batch to members.

**Hidden**: an administrator has withdrawn one photo; it stays hidden when its
batch is published again.
_Avoid_: deleted, removed

**Member**: a family member with a login, who signed up through an invite (the
first administrator excepted).
_Avoid_: user (in the UI), guest

**Administrator**: a member who imports, publishes, hides and manages members
(`is_staff`). The first one is made on the server with `manage.py createadmin`.
_Avoid_: admin, superuser, staff (in the UI)

**Invite**: a single-use link an administrator gives one person to sign up.

**Login link**: a link that signs a member in without a password.

**Digest**: the weekly email of what is new, for members who opt in.
