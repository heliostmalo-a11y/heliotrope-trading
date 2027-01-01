# Héliotrope Trading Marché

Logiciel de bureau **gratuit** pour suivre les indices (CAC 40, DAX, Dow Jones, Nasdaq-100) et des actions, calculer une position sur turbos et surveiller des niveaux de prix. Windows, Python 3 + Tkinter, **bibliothèque standard uniquement** (aucune installation de paquet).

> Aide à la décision, **pas un conseil en investissement**. Le logiciel ne passe **aucun ordre**. Les cours affichés sont **indicatifs** (sources gratuites, parfois différées), seul le cours de votre courtier fait foi. Les produits à effet de levier (turbos, CFD…) peuvent faire perdre tout le capital investi.

![Graphique](docs/graphique.png)

## Fonctions
- **Récap** : tableau et cartes des indices suivis (cours, variation, plus haut / plus bas, heure de la dernière lecture).
- **Graphique** : bougies de 3 min à 1 mois, SMA 50 / 200, RSI, Bollinger, Squeeze Momentum, MACD, Supertrend, Ichimoku, stochastique, ADX / DMI, canaux de Donchian et Keltner, zones de liquidité, structure de marché (HH / HL / LH / LL), étendue probable à 5 séances (volatilité, sans direction annoncée), dessins (lignes, Fibonacci, Gann, formes, texte, mesure), alertes de prix, replay, favoris de fenêtre.
- **Veilleur** : surveillance de niveaux saisis par l'utilisateur, alertes sonores et par e-mail.
- **Liquidité** : carte des zones de prix autour du cours.
- **Calculateur** : taille de position, levier et distance au stop sur turbos.
- **Journal** : import des transactions du courtier, statistiques (gain, taux de réussite, perte maximale par trade).
- **Forum** et **Soutenir** : liens vers les discussions GitHub et une page de don libre, ouverts dans le navigateur seulement si vous cliquez. Un don ne débloque aucune fonction.
- Thèmes clair / nuit, indicateurs supplémentaires ajoutables sous forme de fichiers Python dans `indicateurs/` (exécutés seulement après autorisation).

## Installation
**[Télécharger l'installateur Windows](https://github.com/heliostmalo-a11y/heliotrope-trading/releases/latest)** (16 Mo, Windows 10 ou 11 en 64 bits) : Python n'est pas nécessaire, aucun droit administrateur n'est demandé.

L'installateur n'est pas signé : Windows peut afficher « Windows a protégé votre ordinateur ». Comparez d'abord l'empreinte SHA-256 indiquée sur la page de téléchargement, puis « Informations complémentaires » > « Exécuter quand même ».

### Ou depuis les sources
1. Installer [Python 3.8+](https://www.python.org/downloads/) pour Windows (avec Tkinter, option par défaut).
2. Télécharger ce dépôt (bouton *Code > Download ZIP*).
3. Double-cliquer sur `calculateur_turbos.pyw` (ou `Lancer_calculateur.bat`).

Pour fabriquer l'installateur : `installateur\construire.ps1`.

La désinstallation retire le programme et garde vos données. Pour les effacer, utilisez « Effacer mes données… » dans le logiciel avant de désinstaller.

Les réglages, le journal et les dessins sont enregistrés **sur votre PC uniquement**, dans `%APPDATA%\HeliotropeTrading`. Aucun compte, aucune télémétrie, aucune publicité. Le bouton « Confidentialité, données et crédits » permet de voir, exporter ou effacer ces données.

## Cours (gratuits)
Sources utilisées sans clé : Yahoo Finance, abcbourse.fr (CAC 40), SG et BNP Paribas (turbos). Respectez leurs conditions d'utilisation (usage personnel).
Facultatif, pour des cours plus réguliers : clés d'API **personnelles et gratuites** de [Twelve Data](https://twelvedata.com) et [Finnhub](https://finnhub.io), à placer dans les variables d'environnement `TWELVEDATA_API_KEY` et `FINNHUB_API_KEY` ou dans un fichier `cles_cours.json` dans `%APPDATA%\HeliotropeTrading` :
```json
{"TWELVEDATA_API_KEY": "votre_cle", "FINNHUB_API_KEY": "votre_cle"}
```
Ce fichier est ignoré par Git : ne le publiez jamais.

## Tests
```
python -m unittest discover -s tests
```

## Licence
[PolyForm Noncommercial 1.0.0](LICENSE) : utilisation, copie et modification **gratuites pour un usage personnel et non commercial** ; **vente, revente et usage commercial interdits**. Fourni « tel quel », sans garantie. Voir aussi [CONDITIONS_UTILISATION.md](CONDITIONS_UTILISATION.md) et [CONFIDENTIALITE.md](CONFIDENTIALITE.md).

Exception : `indicateurs/zones_liquidite.py` est la traduction d'un script de JustinNorok et reste sous [Mozilla Public License 2.0](https://mozilla.org/MPL/2.0/).

Le thème « Squeeze Momentum » reprend la méthode publique de LazyBear ; les indicateurs sont recalculés en Python d'après leurs formules publiques.
