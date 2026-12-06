#!/bin/sh
# Reads `git diff --numstat` lines (added, deleted, path; "-" counts mean a binary file)
# and prints the paths that are family data (plan photos-v1 P16); fails when any.
# The repository is public, and a pushed file stays in its history.
rows=$(cat)
site='^project/static/'
built='\.mo$'   # compiled translations, made from the .po beside them
media='\.(jpe?g|png|gif|webp|bmp|heic|heif|avif|jxl|tiff?|dng|cr2|nef|arw|psd|pdf|mp4|mov|m4v|avi|3gp)$'
tables='\.(sql|csv|dump)$'   # database dumps and exports; the site's own data may be csv
other='(^|/)manifest\.csv$|(^|/)\.conf($|\.)|\.(zip|tgz|gz|tar|7z|rar)$|^\.plans(/|$)|^"'
binary=$(printf '%s\n' "$rows" | awk -F'\t' '$1 == "-"' | cut -f3- | grep -v "$site" | grep -v "$built")
named=$(printf '%s\n' "$rows" | cut -f3- | grep -iE "$media" | grep -v "$site")
dumped=$(printf '%s\n' "$rows" | cut -f3- | grep -iE "$tables" | grep -v "$site")
kept=$(printf '%s\n' "$rows" | cut -f3- | grep -iE "$other")
bad=$(printf '%s\n%s\n%s\n%s\n' "$binary" "$named" "$dumped" "$kept" | grep -v '^$' | sort -u)
[ -z "$bad" ] && exit 0
printf 'Family data must not be committed (plan P16):\n%s\n' "$bad" >&2
exit 1
