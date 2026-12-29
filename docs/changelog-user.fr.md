# Changelog utilisateur — Hoard 🐦

Journal des changements visibles par l'utilisateur, sans jargon technique.

---

## [Non publié]

### Ajouté

- **Choix aléatoire.** Le bouton 🎲 de la barre de tri lance une vidéo au hasard parmi celles affichées, plutôt une que tu n'as pas vue depuis longtemps. Celles vues récemment sortent très rarement. À la manette, c'est **X** dans la liste, ou la ligne « 🎲 Choix aléatoire » du menu, aussi pendant la lecture. Le filtre par tag et la recherche sont respectés.

### Modifié

- **Manette : marquer vu / non vu depuis la liste passe sur L1 + X** (profil Standard). X seul, qui ne répondait pas dans la liste, lance maintenant le choix aléatoire. Le menu propose toujours « Marquer vu ».

### Modifié

- **Manette : changer de profil d'une seule main.** Ouvre la carte des boutons (Start, ou « 🎮 Aide manette » dans le menu en profil main droite) et appuie sur **A** : Hoard passe à l'autre profil et la carte se met à jour. B la ferme. Avant, la manette droite seule ne pouvait pas quitter le profil Standard.

- **Un joystick ou un volant branché ne perturbe plus la manette.** Hoard ne lit plus qu'une seule manette à la fois : une manette de jeu classique d'abord, sinon celle dont tu viens de te servir. Une manette des gaz laissée à fond ne fait plus défiler la liste ni avancer la vidéo toute seule. Paramètres › Manette affiche la manette lue.

- **Manette, profil « main droite seule » : la gâchette sert de touche de combinaison.** À une main, la gâchette R2 se tient plus facilement que R1. Dans ce profil, maintiens donc **R2** pour les sauts au stick, supprimer (B) et déplacer (X), et **R1** pour déplacer l'image zoomée ou regarder autour en VR. R1 + R2 + stick zoome toujours. Le profil Standard ne change pas.

### Ajouté

- **Lire dans VideoFrameVR, pas seulement dans FramePlayerX.** Dans Paramètres › « 🥽 Lecteur du casque », choisis le lecteur que tu utilises sur le Steam Frame : FramePlayerX ou VideoFrameVR. Les vidéos ouvertes dans Hoard partent dans ce lecteur, et Hoard revient à la liste quand tu fermes la vidéo, comme avec FramePlayerX. Chaque lecteur a son identifiant Steam, pour que Hoard puisse le lancer ; le guide explique où le trouver. Hoard garde aussi la connexion active, ce que VideoFrameVR exige pour ne pas la couper au bout de 3 secondes.

### Corrigé

- **xHamster : la vraie vidéo en meilleure qualité, plus la pub.** Envoyée pendant la pub qui précède la vidéo, la bookmarklet téléchargeait la pub ; envoyée après, elle prenait la vidéo en 240p. Elle envoie maintenant la vidéo du lecteur dans la meilleure qualité proposée. Pendant la pub, elle n'envoie rien et affiche ❌ « Pub en cours ou vidéo pas encore lancée » : relance-la une fois la vidéo en lecture. **Pour en profiter, réinstalle la bookmarklet** : Paramètres › Bookmarklet, glisse à nouveau le bouton « 📥 Hoard Download » dans ta barre de favoris (et supprime l'ancien). Dans PadView, recolle-la aussi pour chaque site.
- **xHamster : la bookmarklet télécharge de nouveau, et dans la meilleure qualité.** xHamster a encore changé sa page début décembre, et le téléchargement échouait (« No video formats found »). La bookmarklet envoie maintenant la playlist que le lecteur de la page a chargée, et Hoard cherche la meilleure qualité disponible avant de télécharger. **Pour en profiter, réinstalle la bookmarklet** : Paramètres › Bookmarklet, glisse à nouveau le bouton « 📥 Hoard Download » dans ta barre de favoris (et supprime l'ancien). Dans PadView, recolle-la aussi pour chaque site.
- **La bookmarklet télécharge de nouveau sur xHamster.** Depuis la France, xHamster demande une vérification d'âge que seul ton navigateur a passée : Hoard ne pouvait pas ouvrir la page et le téléchargement échouait (« No video formats found »). Sur xHamster, la bookmarklet prend maintenant l'adresse de la vidéo directement dans la page. **Pour en profiter, réinstalle la bookmarklet** : Paramètres › Bookmarklet, glisse à nouveau le bouton « 📥 Hoard Download » dans ta barre de favoris (et supprime l'ancien).
- **La bookmarklet télécharge la vraie vidéo, plus un aperçu ou une pub.** Sur certains sites (xHamster par exemple), elle récupérait l'aperçu de la barre de lecture ou une webcam publicitaire au lieu de la vidéo. Elle prend maintenant la plus grande vidéo de la page, et laisse yt-dlp faire quand le site protège son lecteur. **Pour en profiter, réinstalle la bookmarklet** : Paramètres › Bookmarklet, glisse à nouveau le bouton « 📥 Hoard Download » dans ta barre de favoris (et supprime l'ancien).

### Ajouté

- **« À éditer » et « À identifier », deux tags à part.** Dans `[[_keep`, la barre de filtrage commence par deux filtres en pointillés : « ✂ À éditer » (comme avant, avec la case « Masquer les non identifiées ») et « 🔍 À identifier », qui montre les vidéos dont la fiche reste à vérifier. Les tags « Edit » et « Identify » ne sont plus mélangés aux autres tags. Dans la fenêtre 🏷, deux boutons « 🔍 À identifier » et « ✂ À éditer » les posent ou les retirent. Pendant qu'une vidéo se lit à côté de la liste, les tags de chaque ligne sont masqués : les lignes restent compactes.
- **Garder pour éditer.** Dans la fenêtre de déplacement, « ✂ Garder pour éditer » range la vidéo entière dans `[[_keep` avec les tags « Identify » et « Edit » : Stash peut l'identifier avant que tu la coupes. Toute vidéo gardée reçoit « Identify », que Hoard ne retire jamais : tu le retires dans Stash une fois la fiche vérifiée. Le filtre « ✂ À éditer » de `[[_keep` montre ce qu'il reste à éditer. « Exporter les segments » propose `[[_keep`, la coupe reprend la fiche de la vidéo d'origine, et l'original part dans `[[_edited` (sauf si tu coches « Garder l'original à sa place »). Hoard ne vide jamais `[[_edited`.
- **Les tags et la note de Stash, depuis Hoard.** Dans `[[_keep`, le bouton 🏷 gère les tags de Stash : les suggestions sont tes tags Stash (les plus utilisés d'abord), un tag nouveau est créé dans Stash, et la barre de filtre de la liste filtre sur eux. Tu peux aussi noter la vidéo de 1 à 5 étoiles, dans la même fenêtre ou par « ★ Note » au menu de la manette. Ailleurs, les tags de Hoard ne changent pas.
- **Le titre de Stash dans la liste.** Dans `[[_keep`, une vidéo qui a un titre dans Stash apparaît sous ce titre, avec son nom de fichier en petit dessous. Le tri par nom suit le titre.
- **Hoard et Stash travaillent ensemble.** Tu continues de trier dans Hoard avec tes dossiers rapides : tout ce que tu ranges dans `[[_keep` (dossier rapide, déplacement, renommage, ✂ ou export des segments) arrive dans Stash avec ta position de lecture. Pour ces vidéos, Hoard affiche ce que Stash sait : la vignette, la note, le studio et les performers dans la liste, les vignettes au survol de la barre de lecture et les markers dans le lecteur, et tout ça dans FramePlayerX aussi. Ce que tu regardes est recopié dans Stash. Dans `[[_keep`, déplacer et supprimer passent par Stash pour qu'il ne perde rien. À régler dans Paramètres › Stash ; le mode d'emploi est dans le guide, section « Stash ».

### Corrigé

- **Ce que Stash trouve en identifiant une vidéo apparaît enfin dans la liste** (titre, studio, performers) : avant, seule la vignette s'affichait.
- **Plus de message Steam « déjà lancé » quand FramePlayerX tourne déjà.** Hoard lui envoie la vidéo sans le relancer. FramePlayerX reste alors derrière le navigateur : l'écran de Hoard te rappelle d'y passer par le bouton Steam › FramePlayerX › « Reprendre le jeu ».
- **Quand la lecture dans FramePlayerX échoue, Hoard dit pourquoi, et le message reste à l'écran** jusqu'à ce que tu reviennes du casque, avec « ↩ Retour » (ou B) pour revenir à la liste. Et si le serveur ne trouve pas le nom du casque que tu enregistres, Hoard te prévient tout de suite : mets plutôt son adresse IP (le guide explique comment la garder fixe).

### Ajouté

- **Parcourir dans Hoard, regarder dans FramePlayerX.** Dans le casque, une vidéo ouverte dans Hoard se lit dans FramePlayerX, là où tu t'étais arrêté, et Hoard revient à la liste quand tu la fermes, avec ta progression à jour. À régler une fois dans Paramètres › FramePlayerX (nom du casque et identifiant Steam), puis à activer dans le casque seulement. Le mode d'emploi est dans le guide, section « Parcourir dans Hoard, lire dans FramePlayerX ».
- **Hoard s'ouvre dans FramePlayerX, sur le Steam Frame.** Ajoute Hoard comme source « HereSphere » dans FramePlayerX : tu y retrouves tes vidéos en cours, celles vues récemment, celles pas encore vues et tes dossiers rapides, chacune dans le bon format VR. Ce que tu regardes dans le casque remonte dans Hoard, « en cours » ou « vu ». Le mode d'emploi est dans le guide, section « FramePlayerX / HereSphere ».

## [v2.9.0] — 2026-11-12

Grosse version : Hoard devient utilisable en VR et entièrement pilotable à la manette, Steam Frame compris.

- Les vidéos 180° côte à côte se regardent enfin : à plat sur un écran normal, en relief dans des lunettes XR ou dans un casque VR.
- La profondeur se règle à la manette en regardant l'image, et elle est retenue pour chaque fichier.
- Toute l'interface peut s'afficher en côte à côte pour des lunettes XR.
- À la manette, la main gauche règle le volume, la vitesse et les sauts. On peut zoomer dans une vidéo, et un profil permet de jouer avec la seule main droite du Steam Frame.
- Plus besoin de retaper son mot de passe à chaque fois, et le bouton de téléchargement des favoris refonctionne.
- Sécurité : Hoard ne tourne plus avec tous les droits sur le NAS, et il est mieux protégé contre les sites visités.
- Un dossier que Hoard n'a pas le droit de lire ne bloque plus l'application.
- Des diagnostics de la manette et des formats vidéo sont dans les Réglages.

### Ajouté

- **Hoard se pilote avec la seule manette droite du Steam Frame.** Un nouveau profil de manette, « Steam Frame, main droite seule », regroupe les commandes utiles sur A, B, X, Y, R1, R2 et le stick droit : parcourir la liste et les fenêtres au stick, régler le volume et la vitesse, sauter dans la vidéo, déplacer ou supprimer un fichier, zoomer. Le profil se choisit dans les Réglages ou dans le menu de la manette, et il ne change que l'appareil où on le choisit.
- **Un diagnostic des formats vidéo dans les Réglages.** Le bouton « Tester les
  codecs » dit quels formats (H.264, HEVC, VP9, AV1) le navigateur de l'appareil
  sait lire. Pratique quand une vidéo ne se lit pas sur un appareil alors
  qu'elle se lit sur un autre.
- **Un diagnostic de la manette dans les Réglages.** La section Manette affiche
  maintenant ce que le navigateur voit : manette détectée ou non, boutons
  enfoncés en direct. Pratique quand la manette ne répond pas et qu'on n'a pas
  de clavier pour chercher pourquoi.

### Corrigé

- **Un dossier que Hoard n'a pas le droit de lire ne bloque plus l'application.** Avant, un seul dossier interdit suffisait pour que la page reste vide avec une erreur ; maintenant Hoard l'ignore (ou l'affiche sans indication vu / en cours) et tout le reste fonctionne.
- **Installation sur Synology : la doc indique le bon groupe à donner à Hoard.** Elle conseillait le groupe de ton compte DSM (souvent `users`), qui n'a pas toujours accès au dossier partagé ; elle explique maintenant comment trouver le groupe autorisé (souvent `administrators`) et le symptôme quand ce n'est pas le bon.
- **Fermer une photo avec B à la manette la ferme vraiment.** Avant, la photo restait à moitié ouverte, et le stick ne déplaçait plus le curseur de la liste ensuite.
- **La manette navigue même quand l'appareil en voit deux.** Sur certains appareils (le Steam Frame en particulier), le navigateur voit deux manettes ; celle qui ne servait pas empêchait le stick gauche de déplacer le curseur et la croix tenue de défiler.
- **La manette ne se « débranche » plus toute seule.** Dans certains cas la
  lecture de la manette s'arrêtait et ne reprenait pas, même manette branchée
  (par exemple en coupant puis rallumant l'option dans les Réglages). Elle
  repart maintenant d'elle-même, et un bouton « Relancer la lecture de la
  manette » dans les Réglages la remet en route à la main si besoin.
- **La manette marche dans le navigateur du Steam Frame.** Hoard attendait un
  signal de connexion que ce navigateur n'envoie pas : la manette restait
  ignorée. Hoard la cherche maintenant de lui-même, chaque seconde.

### Modifié

- **À la manette, la main gauche règle ce que tu regardes.** Pensé pour les
  manettes du Steam Frame, une par main. Le stick gauche règle le volume (haut /
  bas) et la vitesse tant que tu le tiens (à gauche plus lent, à droite plus
  vite, retour à la normale quand tu le lâches). La croix fait des sauts : ←/→
  30 s, ↑ +60 s, ↓ +15 s. L'avance fine passe au stick droit. Le clic du stick
  droit ne change plus la vitesse ; une vitesse fixe se choisit toujours dans le
  menu Select.

### Ajouté

- **Zoomer dans une vidéo à la manette, comme dans PadView.** Maintiens R2 : le stick gauche zoome (jusqu'à 4×), le stick droit déplace l'image, le clic du stick gauche revient à la normale. Un petit encart en haut à gauche montre le niveau de zoom et la partie de l'image que tu regardes. Le zoom reste quand tu lâches R2 et repart de zéro au fichier suivant.

- **Les vidéos 180° en vrai relief dans un casque VR.** Dans le Steam Frame, le
  mode côte à côte s'affichait à plat, dans une fenêtre. Le nouveau bouton **XR**
  du lecteur fait prendre tout le casque à la vidéo : chaque œil a son image, et
  tu regardes autour de toi en tournant la tête. Les manettes du casque mettent
  en pause, avancent, recentrent et font sortir. Le bouton n'apparaît que si ton
  navigateur sait piloter un casque, et seulement quand Hoard est ouvert en
  https.

- **Un mode d'emploi pour le Steam Frame.** Le guide dit désormais quel
  navigateur utiliser sur le casque (Chromium : avec Firefox, les boutons X et Y
  sont inversés) et comment le lancer pour que la manette soit reconnue. Le
  Steam Controller et les manettes du Frame fonctionnent.

- **Tu peux voir plus large sans perdre le relief là où tu regardes.** Au champ
  de vision juste, la profondeur est bonne mais la vue est serrée — et les deux
  vont ensemble, il n'y a pas moyen de les séparer complètement. Le nouveau
  réglage **Vue élargie** fait au mieux : il ne comprime que **vers les bords**,
  en laissant le centre intact. Le chiffre dit de combien le bord va plus loin :
  **+40 %**, c'est 40 % d'angle en plus sur les côtés.

  Ça se paie là où ça comprime — le relief s'y aplatit et les lignes droites s'y
  incurvent — donc c'est **désactivé par défaut** et ça se règle à ton goût :
  20 à 40 restent discrets. Tu peux l'essayer sans quitter le film, depuis le
  menu **Select**, ou fixer ta valeur dans **Paramètres → Player**.

- **La profondeur des vidéos 180° est juste par défaut.** Le lecteur partait de
  90°, alors que des lunettes XR ne montrent qu'environ 45° à chaque œil : tout
  paraissait géant et lointain, et un objet qui s'approchait enflait
  démesurément pendant que tes yeux disaient qu'il était encore loin. Le défaut
  passe à **45°**, et si tu avais l'ancienne valeur enregistrée elle est reprise
  automatiquement au démarrage.

- **Le réglage s'appelle maintenant « Champ de vision de l'écran ».** Ce n'est
  pas un zoom malgré les apparences : il faut y mettre l'angle que tes lunettes
  — ou ton écran — présentent réellement à un œil, et c'est cette valeur qui
  rend la profondeur correcte. À retenir : plus elle est petite, plus la
  profondeur est juste, et moins tu vois de la scène à la fois. Les deux vont
  ensemble.

- **Tu cales tes yeux au stick, en regardant l'image se caler.** La convergence
  passe sur le **stick gauche, gauche/droite, sous R2** : le réglage suit ton
  doigt — une pichenette ajuste au dixième, une poussée à fond traverse toute la
  plage en deux secondes. Le D-pad garde son pas lent si tu veux finir au
  millimètre. La plage va maintenant jusqu'à **±8°** au lieu de ±3, parce que
  plus tu resserres le champ de vision, plus l'image est agrandie — et le moindre
  décalage entre les deux yeux avec elle.

- **Tes sticks font la même chose en vidéo 180° et sur un écran normal.** Si tu
  as activé *inverser les sticks*, l'avance/recul fin quittait le stick droit dès
  que tu passais en VR et n'y revenait qu'en sortant. Maintenant, dès que tu
  relâches **R2**, les deux sticks reprennent exactement leurs rôles habituels —
  avance/recul, volume, et la vitesse au clic du stick droit. **R2** maintenu
  reste le seul moment où le stick droit sert à regarder autour.

- **Tu gardes la barre du lecteur et le temps sous les yeux en vidéo 180°.**
  Jusqu'ici, dès que le lecteur passait en côte à côte, la barre de progression,
  la bulle de volume et l'afficheur du temps disparaissaient — ils auraient été
  coupés en deux et illisibles. Avec l'écran entier en côte à côte ce n'est plus
  le cas : chaque œil reçoit une image complète, donc chacun reçoit aussi sa
  barre. Tu sais de nouveau où tu en es dans le fichier sans avoir à toucher à
  quoi que ce soit.

- **Toute l'interface s'affiche en côte à côte pour des lunettes XR.** Avec des
  lunettes en mode 3D, l'image est coupée en deux tout le temps, pas seulement
  pendant une vidéo : l'écran du code, la liste des fichiers, les photos, les PDF
  et les fenêtres tombaient donc à cheval sur la coupure, et chaque œil n'en
  voyait qu'une moitié. Il fallait sortir les lunettes du mode 3D — dix secondes
  d'écran noir, et parfois des réglages à refaire.

  Désormais un seul geste dessine **toute** l'application deux fois, une par œil :
  **L1 + R1 + Select** à la manette, **Y** au clavier. Le même geste l'éteint, donc
  l'allumer par erreur sur un écran normal ne t'enferme nulle part. Ça se trouve
  aussi dans le menu **Select** et dans **Paramètres → Lunettes XR**.

  Les deux yeux voient la même image : ce n'est pas de la 3D, et c'est justement
  ce qui la rend lisible et reposante.

- **Ce réglage-là ne suit pas d'un appareil à l'autre.** Le Deck avec les lunettes
  le garde allumé, ton iPad et ton laptop ne le voient jamais. Il reste en place
  après un rechargement de la page, et il est déjà là quand l'écran du code
  apparaît.

- **Une vidéo ordinaire reste visible des deux yeux, sans travail en double.** Le
  fichier n'est téléchargé qu'une fois et décodé qu'une fois : l'œil droit reçoit
  une copie de l'image, pas une seconde lecture.

- **Une vidéo 180° garde tout son relief.** C'est la seule chose de l'écran que
  tes deux yeux ne voient pas à l'identique, et c'est voulu : ce genre de fichier
  contient deux images différentes, une par œil, et c'est cette différence qui
  fait la profondeur. Mets le lecteur en côte à côte (touche **V** ou le menu
  **Select**) et chaque moitié de l'écran reçoit son œil, en entier. Le réglage
  « image étirée ou non » n'a plus d'objet dans ce mode et disparaît du menu.

- **Tu règles la vue VR à la manette, en voyant l'image changer.** Maintiens
  **R2** pendant la lecture : le **stick gauche** zoome, le **D-pad gauche/droite**
  ajuste la convergence, le **clic du stick gauche** remet le zoom et celui du
  **stick droit** recentre le regard. Plus besoin d'ouvrir un menu qui recouvre
  justement l'image que tu essaies de juger. Tant que R2 est maintenu, les autres
  boutons ne font rien : la manette pilote la vue et rien d'autre.

- **La convergence est retenue pour chaque fichier.** Si une vidéo te fatigue les
  yeux et que tu l'ajustes, le réglage revient tout seul la prochaine fois que tu
  l'ouvres — et les autres vidéos ne sont pas touchées. C'est voulu : la gêne
  vient de la façon dont la vidéo a été tournée, pas de tes yeux.

- **Tu ne retapes plus ton mot de passe à chaque fois.** Depuis que Hoard demande
  un identifiant, chaque nouvelle fenêtre du navigateur réclamait à nouveau tes
  identifiants, dans une petite fenêtre grise du navigateur — pénible à remplir à
  la manette sur le Steam Deck, et qui n'avait rien à voir avec le reste de Hoard.

  Hoard a maintenant **son propre écran de connexion**, aux mêmes couleurs que le
  reste, et il se pilote entièrement à la manette : le D-pad passe d'un champ à
  l'autre, **A** ouvre le clavier, **A** sur le bouton valide.

  **Tu te connectes une fois, et c'est retenu 30 jours** — un délai qui repart à
  zéro dès que tu utilises Hoard. En usage régulier, tu ne ressaisis donc jamais
  rien. Chaque appareil a sa propre connexion.

  Si ta connexion expire pendant que tu navigues, l'écran revient et **tu reprends
  exactement où tu étais** : le dossier ouvert et la vidéo en cours ne sont pas
  perdus.

  Pour tout déconnecter d'un coup (un appareil perdu, par exemple), il y a un
  moyen côté serveur : voir le guide d'installation, variable `HOARD_SECRET_KEY`.

  À noter : **le code PIN reste une autre chose.** Il verrouille l'écran d'une
  session déjà ouverte sur ton appareil ; la connexion, elle, décide si le serveur
  te répond. Les deux continuent de fonctionner indépendamment.

- **Hoard reconnaît tout seul tes fichiers VR.** Un petit 🥽 apparaît dans la liste
  à côté de ceux qu'il a repérés — au nom du fichier, et à la forme de l'image une
  fois celui-ci ouvert. Il ne bascule pas en mode VR pour autant : le bouton se met
  simplement en évidence, parce qu'ouvrir un fichier pour y jeter un œil ne doit pas
  te catapulter dans une vue de casque.

  En revanche, **le mode que tu choisis est retenu pour ce fichier** et remis en
  place à la réouverture, même depuis une autre machine. Et si Hoard se trompe sur
  un fichier, coupe le mode dessus : il ne te le reproposera plus.

- **Les réglages VR sont dans Paramètres → Player** : champ de vision, vitesse du
  regard à la manette, image étirée ou non, et convergence. Un changement s'applique
  tout de suite, sans recharger la page.

- **Les vidéos VR 180° sont enfin regardables.** Ces fichiers contiennent deux
  images accolées, une par œil, chacune étirée pour couvrir un demi-tour
  d'horizon : affichés tels quels, ils ne ressemblaient à rien. Le bouton 🥽 du
  lecteur (ou la touche **V**) redresse l'image et te laisse regarder autour de
  toi — au doigt, à la souris, ou au stick droit de la manette. Un deuxième appui
  passe en affichage côte à côte, celui qu'attendent des lunettes XR en mode 3D ;
  un troisième revient à l'image normale. **Maj+V** remet le regard au centre.
  Tant que le mode est actif, glisser le doigt sert à regarder et non plus à
  avancer dans la vidéo ou à régler le son, qui restent au clavier, aux boutons et
  au stick gauche.

  Une précision utile : ces fichiers sont très lourds, et Hoard te les envoie sans
  les convertir. C'est donc l'appareil sur lequel tu regardes qui doit savoir les
  lire. Si ça saccade, c'est là qu'est la limite.

- **L'affichage côte à côte est prêt pour des lunettes XR.** Il passe tout seul en
  plein écran et efface les commandes du lecteur pendant ce temps : affichées une
  seule fois sur une image coupée en deux, elles tomberaient à moitié dans chaque
  œil. Tu pilotes à la manette ou au clavier, et tout revient en sortant du mode.
  Si l'image te paraît écrasée ou étirée du double, la touche **B** bascule entre
  les deux façons dont des lunettes lisent ce genre d'image — l'effet se voit tout
  de suite. Un réglage de convergence est disponible dans le menu de la manette,
  à laisser à zéro sauf si un fichier précis te fatigue les yeux.

### Sécurité

- **Hoard est mieux protégé contre les sites web que tu visites.**
  Une page ouverte dans un autre onglet ne peut plus lire ton Hoard, ni y déplacer, supprimer ou relancer quoi que ce soit à ta place.
  La bookmarklet, elle, fonctionne comme avant.
- **Hoard vérifie mieux les adresses qu'on lui demande de télécharger**, pour ne pas aller chercher ce qui se trouve sur ton réseau local.
- **Hoard ne tourne plus avec tous les droits sur ton NAS.**
  Avec Docker, il travaille sous l'identité du propriétaire de ton dossier de vidéos.
  Sur un NAS Synology, ce propriétaire est souvent l'administrateur du système : Hoard le signale alors dans ses logs et continue comme avant, et le guide d'installation explique les deux lignes à ajouter pour qu'il travaille sous ton propre compte.
  Bonus : les fichiers qu'il télécharge t'appartiennent, et se modifient depuis le partage réseau sans droits d'administrateur.
  Si tu avais déjà installé Hoard, le guide d'installation explique comment récupérer les fichiers qu'il a créés jusqu'ici.
- **Les fichiers dont le nom contient une apostrophe s'ouvrent à nouveau** depuis l'historique des téléchargements, le fil d'Ariane et les choix de dossier.
- **Un nom de fichier ou de dossier ne peut plus contenir de saut de ligne** ni d'autre caractère invisible.
- **Le transcodage ne peut plus mettre ton NAS à genoux.**
  Deux vidéos au plus sont converties en même temps ; au-delà, le lecteur te demande de réessayer un instant plus tard au lieu de rester sur un écran noir.

### Corrigé

- **L'interface ne rétrécit plus en plein écran**, dans le Steam Frame comme sur
  un grand écran. Au-delà d'un affichage de 1920×1080, Hoard grossit avec la
  place disponible et garde la même taille apparente. Sur un laptop, un iPad, le
  Steam Deck ou un téléphone, rien ne change.
- **Le badge en coin affiche maintenant R2**, en plus de L1 et R1. Il ne montrait
  pas la couche VR, alors qu'elle en est une : une gâchette qui n'arrive pas
  jusqu'à Hoard — parce qu'elle est remappée dans la configuration de ta manette,
  par exemple — ressemblait exactement à une gâchette qui arrive.

- **Le stick droit ne sert plus à regarder autour sans maintenir R2.** Il le
  faisait tout le temps, ce qui coûtait le **volume** pendant toute une lecture
  VR : le regard occupait le stick, et le volume n'avait plus où aller. Maintiens
  R2 pour regarder autour, relâche pour régler le volume comme partout ailleurs.

- **Le menu de la manette est enfin lisible en mode côte à côte.** Il s'affichait
  une seule fois, au milieu, donc à cheval sur la coupure entre les deux yeux :
  chacun n'en voyait que la moitié. Le menu **Select** et la carte des boutons
  sont maintenant écrits **une fois par œil**, comme les messages du lecteur
  depuis la version précédente.

- **L'image côte à côte a enfin les bonnes proportions dans les lunettes XR.**
  Sur le Steam Deck avec des Viture Beast, les personnages paraissaient trop
  hauts et trop étroits. Hoard devine maintenant tout seul comment tes lunettes
  consomment l'image, à partir de sa forme : un affichage deux fois plus large
  que la normale — celui qu'il faut régler pour obtenir la 3D — n'a pas besoin
  d'être réétiré, un affichage ordinaire si. Il te dit ce qu'il a deviné par un
  message au moment où le mode s'active, et ton propre choix l'emporte toujours.

- **Les messages du lecteur sont enfin lisibles en mode côte à côte.** Ils
  n'apparaissaient tout simplement pas : écrits une seule fois sur une image
  coupée en deux, ils tombaient à moitié dans chaque œil. Ils sont maintenant
  écrits une fois par œil.

- **Changer la disposition côte à côte se fait à la manette, avec L2.** Il
  fallait jusqu'ici un clavier — que le Steam Deck n'a pas — ou passer par deux
  menus. L2 fait le tour des trois réglages : automatique, étirée, non étirée.
  Le bouton B garde son rôle habituel.

- **Le menu de la manette et la carte des boutons s'adaptent enfin à la taille de
  ton écran.** Sur un affichage très large — celui qu'il faut régler pour obtenir
  la 3D sur des lunettes XR — le menu **Select** occupait deux fois moins de place
  qu'ailleurs et devenait pénible à lire. Il grandit maintenant avec l'écran, et
  son texte avec lui. Rien ne change sur un écran ordinaire ni sur téléphone.

- **La carte des boutons — touche Start — n'est plus un dessin de manette, mais
  une liste.** Le dessin gardait la même petite taille quel que soit l'écran, si bien
  que les noms d'actions écrits autour étaient trop petits pour être lus, même sur
  un écran normal. À la place : la liste de toutes les actions, rangée par couche,
  répartie en autant de colonnes que l'écran est large. Deux commandes qui
  n'apparaissaient nulle part y sont enfin — **L3** coupe le son, **R3** change la
  vitesse de lecture — et les sticks y sont décrits dans le bon sens quand tu as
  inversé les deux. Le **D-pad ↑/↓** fait défiler la liste si elle est plus longue
  que l'écran.

- **La vieille fenêtre grise du navigateur ne s'invite plus avant l'écran de
  connexion.** Elle réapparaissait juste avant, et il fallait l'annuler pour voir
  l'écran de Hoard. Elle ne s'affiche plus du tout : tu vas directement sur
  l'écran de connexion.

- **Le bouton de téléchargement de ta barre de favoris refonctionne.** Depuis que
  Hoard demande un identifiant et un mot de passe, cliquer sur le favori depuis une
  page vidéo ne faisait plus rien d'utile : il annonçait « Site incompatible » et
  ouvrait un onglet, alors que le site n'y était pour rien. Ton navigateur, par
  sécurité, ne transmet pas ton mot de passe Hoard depuis le site de quelqu'un
  d'autre — le favori n'avait donc aucun moyen de prouver que c'était bien toi.

  Il en a un maintenant : **le lien du favori contient un jeton personnel**, qui
  autorise seulement deux choses, lancer un téléchargement et en suivre
  l'avancement. Il ne donne accès ni à tes fichiers, ni à tes réglages. Comme ce
  jeton est dans le lien, **il faut réinstaller le favori** : ouvre les paramètres
  et glisse à nouveau le lien dans ta barre. Si tu diffuses ce lien par mégarde, le
  bouton **🔑 Nouveau jeton** le rend aussitôt inutilisable.

- **Quand quelque chose échoue, le favori te le dit.** La petite fenêtre de suivi
  pouvait rester indéfiniment sur « Analyse de l'URL… » sans jamais rien annoncer.
  Elle affiche désormais ce qui s'est passé : accès refusé (avec la marche à suivre),
  téléchargement en échec, ou suivi interrompu.

- **Le tri de la liste reste celui que tu as choisi.** Passer la liste en « Vu »
  (ou en « Nom », en « Taille »…) tenait jusqu'à la fermeture de Hoard : en
  revenant, tout était retombé sur « Date ». Le tri est maintenant enregistré, et
  retrouvé tel quel à la réouverture — y compris si tu reprends sur la tablette
  après le laptop. Le réglage des paramètres, renommé **Tri de la liste**, affiche
  simplement le tri en cours ; enregistrer les paramètres ne le remet plus à zéro.

## [v2.6.5] — 2026-09-21

### Sécurité

- **Hoard dit maintenant s'il est protégé ou non.** Au démarrage, il affiche
  clairement si un mot de passe est demandé à l'entrée, ou si l'accès est
  ouvert à tous. C'est important si ton Hoard est accessible depuis Internet :
  sans mot de passe, n'importe qui connaissant l'adresse peut voir, déplacer et
  **supprimer** tes fichiers. Rien ne change pour un Hoard utilisé uniquement
  chez toi, sur ton réseau.
- **À savoir : le code PIN ne protège pas contre ça.** Il verrouille l'écran de
  Hoard, ce qui évite qu'on farfouille dans tes fichiers en passant devant la
  tablette. Mais il n'empêche pas d'accéder à Hoard par un autre moyen que son
  interface. Pour ça, il faut le mot de passe d'entrée, décrit dans le guide
  d'installation.
- **Activer le mot de passe ne casse plus la surveillance de Hoard.** Le
  mécanisme qui vérifie que l'application tourne correctement se faisait refuser
  l'entrée et signalait une panne alors que tout allait bien.

## [v2.6.4] — 2026-09-15

### Nouveautés
- **Toute la navigation à la manette, par un seul bouton.** **Select** ouvre un menu qui propose ce qui s'applique là où tu es : le tri (les cinq critères et le sens), le filtrage par tag, créer un dossier, rafraîchir, chercher, l'accueil, les téléchargements, les réglages — et, sur le fichier ou le dossier sélectionné, l'ouvrir, le renommer, le tagger, l'épingler, le déplacer, le supprimer ou le marquer vu. D-pad pour parcourir, A pour valider, B pour fermer. Jusqu'ici la barre de tri et les boutons de ligne n'étaient accessibles qu'au doigt ou à la souris.
- **Le même menu pendant la lecture** : **Select** l'ouvre aussi quand une vidéo est en cours, avec ce qui sert là — régler le départ du dossier, marquer vu, les sous-titres, l'affichage, la vitesse, l'export des segments, renommer, déplacer, supprimer, fermer. Le réglage **⏱ Départ du dossier** n'était atteignable qu'au doigt ou à la souris : c'était le dernier bouton de Hoard dans ce cas.
- **Marquer un média vu ou non vu sans l'ouvrir** : dans le menu, ou avec **X** directement sur la liste. Pratique pour un film déjà vu ailleurs, ou pour repartir de zéro sur une série. Marquer « non vu » efface aussi la position de lecture, pour ne pas reprendre au milieu d'un fichier affiché comme jamais ouvert.

- **Nouveau tri « Vu »** dans la barre de tri : il classe par date du dernier visionnage. Un dossier remonte en tête dès que tu regardes une vidéo **quelque part en dessous**, même enfouie dans plusieurs sous-dossiers — ce que le tri « Date » ne pouvait pas faire, puisqu'il montre la date des fichiers sur le disque et que regarder une vidéo ne change rien sur le disque. Les deux tris coexistent : « Date » pour voir ce qui vient d'arriver, « Vu » pour retrouver où tu en étais. Ce que tu n'as jamais ouvert est regroupé en fin de liste.

### Corrections
- **Un fichier du même nom à destination ne bloque plus le déplacement.** Déplacer une vidéo vers un dossier qui contenait déjà ce nom pouvait laisser le déplacement « en cours » indéfiniment, sans message ni résultat. Hoard demande maintenant quoi faire : **Écraser** remplace définitivement le fichier qui s'y trouvait, **Annuler** ne touche à rien. La fenêtre se pilote à la manette comme au clavier, et démarre sur *Annuler*. Au passage, un fichier ne peut plus être remplacé sans qu'on l'ait demandé — ce qui pouvait arriver en silence jusqu'ici.
- **Un dossier déplacé emporte tout ce qu'il contient**, progression de lecture et tags compris. Jusqu'ici ils étaient perdus. Les tags survivent aussi à un renommage, et supprimer un dossier ne laisse plus traîner les informations de son contenu.
- **La sélection à la manette est enfin visible dans toutes les fenêtres.** Dans huit d'entre elles — tags, renommage, nouveau dossier, parcourir, sélecteur de destination, téléchargements, code PIN — le curseur se déplaçait sans rien afficher : on validait à l'aveugle.
- **La manette ne traverse plus les fenêtres.** Quand une fenêtre était ouverte (tags, renommage, nouveau dossier, téléchargements…), la manette continuait de piloter la liste **derrière** : le D-pad y déplaçait une sélection invisible et A pouvait ouvrir un fichier par-dessous. Ces fenêtres se parcourent maintenant à la manette, et **B** les ferme. L'écran de code PIN se saisit lui aussi à la manette.
- **Plus de boutons qui ne répondent pas** dans la liste de fichiers : quatre d'entre eux étaient associés à des commandes du lecteur vidéo et ne faisaient rien tant qu'aucune vidéo n'était ouverte. **Start** réaffiche la carte des boutons, qui était devenue inaccessible depuis la liste.

## [v2.6.0] — 2026-08-25

### Nouveautés
- **Relancer un téléchargement depuis l'historique** : un bouton **↻** sur chaque ligne remet la même vidéo en file d'attente. C'est la réponse aux vidéos perdues : le fichier n'est pas récupérable, mais son adresse est toujours dans l'historique, donc un clic suffit pour retenter. Hoard conserve désormais aussi la page d'origine du téléchargement, sans quoi beaucoup de sites refuseraient la relance. Si tu relances quelque chose qui avait déjà réussi, Hoard prévient : tu obtiendras un second fichier à côté du premier.
  - À savoir : les cookies de ta session ne sont pas conservés (ce sont des identifiants). Pour les sites qui demandent une connexion, c'est le fichier `cookies.txt` des réglages qui prend le relais.

### Améliorations
- **Boutons plus faciles à toucher** dans l'historique des téléchargements : les icônes ↻ et ✕ étaient minuscules, leur zone de clic est maintenant confortable au doigt.

## [v2.5.2] — 2026-08-25

### Corrections
- **Un site qui ne répond plus ne bloque plus la file** : si un serveur acceptait la connexion puis se taisait, le téléchargement restait suspendu pour toujours — et comme Hoard télécharge un fichier à la fois, tous les suivants attendaient derrière sans jamais démarrer. Un délai d'attente est désormais appliqué (30 secondes de silence), après quoi le téléchargement échoue proprement et la file repart.
- **Le bouton « Parcourir… » pour choisir le dossier de téléchargement ne répondait pas** : la fenêtre de sélection s'ouvrait bel et bien, mais **derrière** la page des réglages — donc invisible. Et même au premier plan elle serait apparue vide lorsque le dossier configuré n'existait pas encore. Les deux sont corrigés : la fenêtre passe devant, et si le dossier est introuvable elle revient à la racine en le signalant.

## [v2.5.1] — 2026-08-25

### Corrections
- **Des vidéos disparaissaient alors que Hoard affichait « Terminé »** — c'était la cause des pertes. La bookmarklet donne au fichier le titre de la page web ; or un même site donne souvent le même titre à toutes ses vidéos. Dès qu'un fichier de ce nom existait, l'outil de téléchargement **abandonnait sans rien dire**, et Hoard affichait quand même la barre à 100 % puis « Terminé ». La vidéo n'était nulle part. Désormais Hoard numérote les doublons — `Ma video.mp4`, puis `Ma video (2).mp4` — comme le fait un navigateur, et surtout il **vérifie que le fichier existe** avant d'annoncer un succès : en cas de problème, l'entrée passe en échec avec un message qui explique quoi faire.
- **Savoir où atterrissent les téléchargements** : le dossier de destination est créé tout seul, donc une adresse mal saisie ne provoquait aucune erreur — elle créait simplement un dossier ailleurs, où tout s'accumulait sans prévenir. Hoard affiche maintenant le **chemin complet** de destination, dans la fenêtre de téléchargement comme dans les réglages, signale quand le dossier n'existe pas encore, et permet de le choisir en naviguant (bouton **Parcourir…**) au lieu de le taper.
- **Nom de fichier trompeur** : pour certaines vidéos, l'historique affichait un nom en `.mp4` alors que le fichier écrit portait une autre extension — « Aller au fichier » ne trouvait alors rien. Le nom affiché est maintenant celui du vrai fichier.
- **Titres contenant un `%`** : ils produisaient un nom de fichier abîmé (« Best of 50%(off) deal » devenait « Best of 50NAeal »). C'est corrigé.

## [v2.5.0] — 2026-08-24

### Nouveautés
- **Historique des téléchargements** : le bouton 📥 garde maintenant la trace de **tout** ce que tu as téléchargé, avec la date et le résultat. Jusqu'ici la liste s'effaçait au bout d'une heure et à chaque redémarrage du NAS : un téléchargement raté ne laissait aucune trace, impossible de savoir s'il avait échoué ou n'était jamais parti. Les échecs affichent désormais leur cause, et un bouton **Aller au fichier** ouvre le dossier du fichier téléchargé. L'historique est conservé sans limite de durée.
- **Consulter le journal depuis Hoard** : **Paramètres → Maintenance → Journal** affiche l'activité du serveur des **30 derniers jours** (téléchargements, erreurs, redémarrages), avec filtre par niveau et bouton de copie. Plus besoin d'ouvrir Portainer pour comprendre ce qui s'est passé.
- **Redémarrer Hoard depuis les réglages** : un bouton **↻ Redémarrer Hoard** dans **Paramètres → Maintenance** relance l'application sans passer par le NAS. Si un téléchargement est en cours, Hoard prévient avant. La page se recharge toute seule une fois le serveur revenu.

### Corrections
- **Téléchargements qui restaient bloqués « en attente » pour toujours** : quand un téléchargement plantait d'une certaine façon, le mécanisme qui traite la file s'arrêtait définitivement — sans le dire. Tous les téléchargements suivants restaient alors en attente indéfiniment, sans jamais démarrer ni signaler d'erreur, jusqu'au redémarrage du NAS. C'est corrigé : un téléchargement en échec affiche désormais son erreur, et les suivants s'enchaînent normalement.
- **Bookmarklet de téléchargement sur certains sites** : sur des sites qui bloquent les requêtes vers un site externe (fréquent sur les sites de streaming chargés de publicités), la bookmarklet affichait juste « Hoard non joignable » sans solution. Elle ouvre désormais automatiquement Hoard dans un nouvel onglet pour terminer le téléchargement dans ce cas.
- **Aide clavier lisible** : la fenêtre d'aide (touche `?`) s'affichait en texte sombre sur fond sombre sur PC/Firefox. Elle est de nouveau parfaitement lisible.

### Améliorations
- **Plein écran plus souple sur PC** : la touche `F` (et le bouton plein écran) affiche maintenant la vidéo en plein cadre **dans la fenêtre du navigateur** (interface masquée), sans passer en plein écran système. Pour un vrai plein écran, utilise `Maj+F` (ou `F11`). Sur iPad/tablette, rien ne change.
- **Touche Échap plus pratique** : sur PC, quand aucune vidéo n'est ouverte, `Échap` remonte d'un dossier dans l'arborescence (comme le bouton B de la manette).

### Nouveautés
- **Galeries d'images** : un dossier rempli d'images (BD, scan, lot de photos) s'ouvre maintenant comme un **album** unique — la première image s'affiche directement et tu fais défiler les pages, au lieu de voir la liste des fichiers. Hoard se souvient de la page où tu t'es arrêté, et l'album affiche son avancement dans la liste (comme une vidéo). Une **barre de miniatures** permet de sauter directement à une image ; à la souris, survole une miniature pour la supprimer (✕) ou la déplacer (›). Les archives BD (.cbz/.zip/.cbr) fonctionnent de la même façon. Un PDF ou un texte glissé dans le dossier reste visible dans l'album avec un aperçu.
- **Sous-titres** : si un fichier `.srt` ou `.ass` porte le même nom que ta vidéo (dans le même dossier), Hoard le détecte automatiquement. Active/désactive les sous-titres avec le bouton 💬, la touche `C` ou la manette. (Les `.ass` sont affichés en texte simple, sans mise en forme.)
- **Renommer fichiers et dossiers** : un bouton ✏ apparaît sur chaque élément de la liste (ou appuie sur `R`) pour le renommer directement depuis Hoard, sans passer par un autre outil. Renommer un dossier conserve la progression de lecture des vidéos qu'il contient.
- **Trier par taille ou par état** : en plus de Date et Nom, tu peux désormais trier la liste par taille de fichier ou par état de lecture (non vu / en cours / vu).
- **Aide aux gestes tactiles** : la première fois que vous ouvrez une vidéo sur un écran tactile, un petit guide montre les gestes disponibles (double-tap pour avancer/reculer, tap pour mettre en pause, glissé pour le volume et la luminosité). Il ne s'affiche qu'une seule fois.

### Améliorations
- **Accessibilité** : les boutons icône (accueil, réglages, lecture/pause, plein écran…) ont désormais un libellé pour les lecteurs d'écran, la navigation au clavier affiche un contour de focus visible, et le texte gris secondaire est plus contrasté donc plus lisible.
- **Retour en cas de problème réseau** : si le serveur est lent à répondre (par ex. NAS en veille) ou injoignable, l'application affiche maintenant un message au lieu de rester figée. Les actions concernées : navigation, recherche, reprise de lecture, déplacement et suppression.

### Sécurité
- **Protection par mot de passe (optionnelle)** : il est désormais possible d'exiger un identifiant et un mot de passe pour accéder à Hoard, pratique si vous l'exposez sur Internet. Cette option s'active lors de l'installation (variables `HOARD_AUTH_USER` / `HOARD_AUTH_PASS`) et reste désactivée par défaut.
- **Code PIN mieux protégé** : le code PIN est maintenant stocké de façon beaucoup plus sûre (hachage salé). Votre PIN existant continue de fonctionner sans rien changer.
- **Réglages — chemin du fichier de cookies** : le chemin saisi pour les cookies de téléchargement est maintenant vérifié au moment de l'enregistrement (il doit s'agir d'un fichier `.txt` existant et lisible). Un message clair s'affiche si le chemin est invalide.

---

## [v2.2.0] — 2026-05-20

### Nouveautés
- **Navigation clavier enrichie** : les touches ↑/↓ déplacent le curseur dans la liste quand aucun média n'est actif, et ajustent le volume pendant la lecture. `Entrée` ouvre l'élément sélectionné. `W` bascule l'état vu/non vu. `[` et `]` diminuent ou augmentent la vitesse de lecture (style VLC : 0,5× → 1× → 1,5× → 2×). `Échap` quitte d'abord le plein écran, puis ferme le player.
- **Manette — L3 / R3** : cliquer le stick gauche (L3) coupe/rétablit le son ; cliquer le stick droit (R3) cycle la vitesse de lecture.
- **Visionneuse d'images** : les photos (JPG, PNG, GIF, WEBP, AVIF…) s'ouvrent directement dans l'interface. Navigation avec les flèches ← / →, bascule entre affichage ajusté et pleine largeur.
- **Lecteur d'archives BD/manga** : les fichiers `.cbz`, `.zip` et `.cbr` s'ouvrent page à page comme une visionneuse d'images.
- **Lecteur PDF** : les fichiers PDF s'affichent directement, avec navigation page à page et contrôles de zoom.
- **Lecteur audio** : les fichiers audio (MP3, FLAC, OGG, M4A, WAV…) se lisent dans un player simplifié avec barre de progression.
- **Suivi de progression universel** : l'état vu/en cours/non vu est maintenant disponible pour les images, PDF, archives et fichiers audio, pas seulement pour les vidéos.
- **Diagramme interactif de la manette Xbox** : l'overlay d'aide (bouton Start) affiche maintenant un diagramme annoté de la manette avec mise en évidence dynamique des couches LB/RB en temps réel.
- **Navigation clavier dans les dialogues** : dans les fenêtres de suppression, déplacement et export, utilisez ↑/↓ pour naviguer entre les options, Entrée pour valider et Échap pour annuler.
- **Aide raccourcis clavier (`?`)** : appuyez sur `?` à tout moment pour afficher/masquer un tableau de tous les raccourcis clavier.
- **D-pad en maintien** : maintenir une direction du D-pad dans la liste de fichiers provoque un défilement continu rapide (400 ms délai initial, répétition 100 ms).
- **Bouton Rafraîchir (↻)** : un bouton `↻` dans la barre de tri remplace le rafraîchissement automatique de 30 secondes. La liste se met à jour à la demande, et toujours automatiquement après une suppression, un déplacement ou une découpe.

### Corrections
- **Transcodage désactivé ignoré** : le player ne respectait pas l'option « Transcodage activé » désactivée dans les Paramètres. Corrigé — un message informatif s'affiche à la place du basculement automatique.
- **Dialogues d'action invisibles en faux-plein-écran** (manette) : les fenêtres Supprimer, Déplacer et Export étaient masquées derrière la vidéo. Corrigé.
- **Image d'aide manette tronquée** : le diagramme de manette dans l'overlay d'aide (Start) était bloqué à 620 px fixes. Il s'adapte maintenant à 75 % de la fenêtre.
- **Curseur manette perdu après rafraîchissement** : le curseur de navigation ne disparaît plus lors d'un rafraîchissement du même dossier (filtre, tri, action fichier).

---

## [v2.1.0] — 2026-05-15

### Nouveautés
- **Tags sur les fichiers** : ajoutez des étiquettes texte libres à vos fichiers et dossiers (bouton 🏷 dans chaque entrée). Les tags apparaissent comme petits badges dans la liste et un filtre par tag s'affiche automatiquement dans la barre de tri.
- **Choisir n'importe quel dossier de destination** : le bouton « 📂 Parcourir… » dans la fenêtre de déplacement permet de naviguer dans toute l'arborescence pour choisir où déplacer un fichier.
- **Recherche de fichiers** : champ de recherche dans la barre de tri pour trouver rapidement un fichier par son nom (recherche récursive dans le dossier courant).
- **Métadonnées vidéo** : codec, résolution, durée et bitrate s'affichent sous le titre du fichier en cours de lecture.
- **Vitesse de lecture** : bouton de cycle 0.5× / 1× / 1.5× / 2× dans les contrôles.
- **Rafraîchissement automatique** : la liste de fichiers se met à jour toutes les 30 secondes quand vous n'êtes pas en train de regarder une vidéo.
- **Dossiers home multiples** : possibilité de définir plusieurs racines de navigation.
- **Racine de démarrage par défaut** : désignez une racine comme point d'entrée par défaut — l'app y navigue directement au lancement et après saisie du PIN, sans passer par le sélecteur. Changez la racine par défaut depuis Paramètres → Racines (bouton ⌂ sur chaque racine non-défaut). Ajouter une nouvelle racine ouvre désormais un sélecteur de dossier au lieu d'utiliser silencieusement le dossier courant.
- **Support manette / gamepad** : Hoard reconnaît désormais les manettes Xbox, Switch Pro, DualSense, Steam Deck et tout contrôleur Bluetooth compatible. Contrôles en lecture : A (play/pause), B (fermer), X (marquer vu), Y (plein écran), D-pad ←/→ (seek), D-pad ↑/↓ (volume), L1 / R1 comme modificateurs pour les sauts longs et les actions avancées. Navigation dans la liste au D-pad. Stick gauche pour le scrubbing, stick droit pour le volume. Un badge en coin indique la couche active (L1/R1), Start affiche la carte de tous les raccourcis. Activation, zone morte et retour haptique configurables dans Paramètres → 🎮 Manette.

- **4 niveaux de seek configurables** : les boutons de saut, les raccourcis clavier, les swipes et les double-taps utilisent désormais quatre durées réglables dans les Paramètres (court, moyen, long, très long — 10 s / 30 s / 60 s / 120 s par défaut).
- **Raccourcis clavier étendus** : Shift+← / → (seek moyen), Ctrl+← / → (seek long), Alt+← / → (seek très long), A (aspect ratio), PageDown / PageUp (vidéo suivante/précédente), I / O (marqueurs IN/OUT), C (découpe), D (déplacement), Suppr (supprimer), S (position initiale du dossier), ? (aide).
- **Confirmation visuelle de chaque seek** : un toast apparaît après chaque saut (bouton, clavier ou swipe) pour indiquer le delta réel.
- **Modaux compatibles plein écran** : les fenêtres Déplacer, Découper, Supprimer et l'aide clavier restent visibles au-dessus du plein écran natif du navigateur.
- **Contrôles plein écran discrets** : le mouvement de la souris ne révèle les contrôles qu'en bas de l'écran (10 %), pour ne pas déranger pendant la lecture.
- **Option désactiver le transcodage** : nouveau réglage dans Paramètres → Player. Quand il est désactivé, Hoard envoie toujours le flux original sans transcodage — utile si votre NAS est lent ou si votre navigateur lit nativement le format.
- **Zoom barre de progression en plein écran** : la taille de la fenêtre de zoom sur la barre de progression (visible en plein écran) est maintenant réglable dans Paramètres → 🎬 Player (« Zoom barre plein écran »). Valeur par défaut : 20 %, de 5 % à 50 %.
- **Indicateur de volume (OSD)** : une barre de volume apparaît en bas à droite du player quand vous modifiez le volume (touches ↑/↓, manette, swipe). Elle affiche l'icône 🔇/🔉/🔊, un niveau visuel et le pourcentage, puis disparaît après 2,5 secondes.
- **Indicateur de progression en plein écran** : l'affichage de position (coin haut droit) montre le temps restant, une barre de progression globale et une barre zoomée qui indique visuellement où vous en êtes dans le fichier.
- **Lecture automatique du fichier suivant** : après une suppression, un déplacement ou une découpe du fichier en cours de lecture en mode plein écran, le fichier suivant démarre automatiquement et le plein écran est réactivé.
- **Découpe multi-segments** : le système de découpe passe à plusieurs segments indépendants. Marquez autant de paires IN/OUT que souhaité avec `I` et `O` (manette : `L1+Y` et `R1+Y`). Les segments validés apparaissent en couleur sur la seekbar. Le bouton `✂ N` ou la touche `E` (`L1+R1+Y` manette) ouvre la modal d'export : choisissez entre exporter les segments séparément ou fusionnés en un seul fichier, indiquez le dossier de destination et optionnellement conservez l'original.

### Corrections
- **Manette — plein écran sous Firefox** : le bouton Y fonctionne désormais pour basculer en plein écran sous Firefox PC (bascule sur le mode plein écran CSS en cas de restriction navigateur).
- **Manette — dialogues en plein écran** : les fenêtres Supprimer et Déplacer sont maintenant visibles et utilisables à la manette en mode plein écran natif (SteamDeck, Edge).
- **Manette — curseur de navigation perdu** : supprimer, déplacer ou découper un fichier ne remet plus le curseur au début de la liste. La position est mémorisée et restaurée après l'action.
- **Manette — vidéo fantôme** : une pression rapide sur A après confirmation d'une action ne déclenche plus la lecture d'une vidéo en arrière-plan.
- **Volume — slider non synchronisé** : le curseur de volume se met désormais à jour correctement quelle que soit la façon dont le volume est modifié (manette, swipe tactile, clavier).

---

## [v2.0.0] — 2026-04-06

### Nouveautés
- Téléchargement vidéo depuis une URL web (YouTube, etc.) via un bookmarklet ou un champ de saisie direct.
- File d'attente de téléchargements séquentiels avec suivi en temps réel.
- Accès sécurisé en HTTPS natif (configurable via certificat).

---

## [v1.0.0] — 2026-04-05

### Nouveautés
- Navigation dans les dossiers de votre NAS depuis un navigateur web.
- Indicateurs visuels d'état de lecture : non vu, en cours (barre + %), vu.
- Lecteur vidéo intégré avec gestes tactiles, raccourcis clavier et reprise automatique.
- Déplacement de fichiers vers des dossiers prédéfinis.
- Suppression de fichiers avec confirmation.
- Application web installable (PWA) sur iPad et laptop.
