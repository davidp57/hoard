# Lot FEAT-RANDOM — Choisir une vidéo au hasard, plutôt parmi les moins récemment vues

Status: 🧑 waiting-human

## Problem Statement

David, 2026-12-29 : « J'aimerais ajouter une option "Choix aléatoire" qui prend dans la liste une vidéo au hasard, en privilégiant celles qui ont été le moins récemment vues. C'est particulièrement utile dans un répertoire comme "keep" ».

## Solution

Un tirage dans la page, sur les vidéos affichées, pondéré par la date de dernière lecture que la liste reçoit déjà (`last_watched`).
Aucun changement côté serveur ni en base.

## Décisions (David, 2026-12-29)

1. **X = choix aléatoire dans la liste, pour les deux profils de manette**, comme « Random » dans PadView. Marquer vu / non vu passe sur L1 + X dans le profil standard, et reste dans le menu.
2. **Les vidéos vues récemment sortent beaucoup plus rarement** : poids au cube du rang (voir le ticket).

## Tickets

| # | Ticket | Status |
|---|--------|--------|
| 01 | [BL-156 — Choix aléatoire dans la liste](tickets/01-random-pick.md) | 🧑 |
