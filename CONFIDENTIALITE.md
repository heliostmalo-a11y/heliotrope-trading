# Héliotrope — Données personnelles et confidentialité (RGPD)

Registre simplifié des traitements (usage personnel, responsable : l'utilisateur du logiciel).

## Principe
- **Tout reste sur le PC**, dans le dossier du logiciel : pas de compte, pas de serveur, pas de cloud, pas de mesure d'audience, pas de publicité.
- **Aucune donnée personnelle n'est envoyée.** Les sources de marché interrogées voient seulement l'adresse IP du PC (comme un navigateur).
- **Le dépôt Git ne contient aucune donnée personnelle** (voir `.gitignore`) : ni réglages, ni journal, ni référentiel des turbos, ni journaux.

## Données stockées localement
| Fichier | Contenu | Conservation |
|---|---|---|
| `reglages.json` | capital, plan de trade, niveaux, actifs suivis, préférences, favoris de fenêtre (indicateurs et dessins), alertes de prix | jusqu'à effacement |
| `journal_transactions.json`, `journal_notes.json` | transactions importées du courtier, commentaires | jusqu'à effacement |
| `turbos.json` | turbos consultés ou tradés | jusqu'à effacement |
| `veille_log.csv` | alertes du veilleur, erreurs du logiciel (type, fonction, ligne ; aucune donnée personnelle) | purge automatique (90 jours par défaut, réglable) |
| `bougies_*.json`, `recap_series.json` | données de marché | 1 500 bougies max / séance du jour |
| `dessins.json` | dessins sur les graphiques | jusqu'à effacement |
| `news_traductions.json` | titres d'actualité traduits (Ollama local) | 2 000 titres max |
| `cles_cours.json` (ou variables d'environnement `TWELVEDATA_API_KEY`, `FINNHUB_API_KEY`) | clés d'API personnelles de Twelve Data et Finnhub, fournies par l'utilisateur ; lues seulement, jamais écrites ni journalisées par le logiciel, hors Git | jusqu'à ce que l'utilisateur les retire |
| `*.bak`, `*.illisible-<date>` | copie de sécurité (version précédente) ; fichier abîmé mis de côté | jusqu'à effacement — effacées avec le fichier d'origine (v76) |

## Services externes (lecture seule, aucune donnée personnelle transmise)
sgbourse.fr, produitsdebourse.bnpparibas.fr, Yahoo Finance (dont le taux EUR/USD), Twelve Data et Finnhub (cours ; seulement si l'utilisateur fournit une clé : la clé est envoyée à ce service seul, en en-tête, avec le symbole demandé ; flux WebSocket Finnhub pour les actions US), yfinance (si installé : mêmes adresses que Yahoo), API d'IG en démo (seulement si activée : identifiant et mot de passe envoyés à IG pour ouvrir la session), abcbourse.fr, flux RSS d’actualité, agenda Forex Factory, chiffres officiels US du BLS (bls.gov). Traduction : Ollama, exécuté sur le PC. Onglets « Forum » (github.com) et « Soutenir » (helioman.fr) : la page s'ouvre dans le navigateur seulement si vous cliquez ; le logiciel n'y envoie rien.

## Droits (Configuration › « Données personnelles et confidentialité »)
- **Accès** : « Voir mes données ».
- **Portabilité** : « Exporter mes données (.zip) ».
- **Effacement** : « Effacer mes données… » (par catégorie, avec confirmation) ; les copies `.bak` et `.illisible-*` de chaque fichier sont effacées avec lui.
- **Minimisation** : durée de conservation du journal des alertes réglable.

## Si le logiciel est un jour diffusé
Il faudra en plus : mentions légales, politique de confidentialité publiée, CGU/CGV, base légale de chaque traitement, information sur les cookies du site, registre RGPD complet, sécurisation de tout serveur de licences (HTTPS, mises à jour, sauvegardes, accès limités).

- v61 : `indicateurs_autorises.json` (local, hors Git) contient seulement les empreintes SHA-256 des fichiers d'indicateurs que tu as autorisés ; aucune donnée personnelle.
