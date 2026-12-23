# En règle

Contrôle les mentions et les fonctions obligatoires d'une boutique en ligne française, avant que quelqu'un d'autre ne le fasse.

Depuis le 19 juin 2026, une boutique en ligne doit proposer une fonction de rétractation en ligne. Depuis le 20 juillet 2025, le lien vers la plateforme européenne de règlement des litiges ne mène plus à rien. En règle cherche ces deux points et une quinzaine d'autres, puis dit quoi corriger, avec la source officielle.

*A command-line checker for the legal notices French online shops must display, including the withdrawal function required since June 2026. Output is in French.*

## Utilisation

Il faut Python 3.10 ou plus récent. Il n'y a rien d'autre à installer.

```sh
git clone https://github.com/NoNouillesCorporation/en-regle
cd en-regle
python3 en_regle.py https://ma-boutique.fr
```

| Option | Effet |
|---|---|
| `./mon-site` à la place de l'adresse | analyse un dossier de fichiers HTML, avant la mise en ligne |
| `--sur-mesure` | tous les produits sont personnalisés pour le client |
| `--json` | résultat lisible par un programme |
| `--pages 40` | nombre maximum de pages lues (25 par défaut) |

Le code de sortie vaut 0 si rien ne manque, 1 s'il manque quelque chose et 2 si l'analyse a échoué. Vous pouvez donc bloquer une mise en ligne tant qu'une mention manque.

## Exemple

```text
À CORRIGER (2)
  - Médiateur de la consommation : Donnez le nom et les coordonnées du médiateur auquel le client peut s'adresser.
  - Lien européen périmé : La plateforme européenne de règlement des litiges a fermé le 20 juillet 2025. Retirez ce lien.
```

## Avec Claude Code

Le dépôt est aussi un skill. Clonez-le dans vos skills, puis demandez « vérifie que ma boutique est en règle ».

```sh
git clone https://github.com/NoNouillesCorporation/en-regle ~/.claude/skills/en-regle
```

## Ce qui est contrôlé

- **Identité** : forme juridique, SIREN ou SIRET (clé de contrôle comprise), adresse, e-mail, téléphone, hébergeur, TVA.
- **Vente** : conditions générales, médiateur, garantie légale, information sur la rétractation, fonction de rétractation, bouton de paiement.
- **Données** : politique de confidentialité, traceurs courants, cases cochées d'avance.
- **Selon le site** : résiliation en ligne si le site parle d'abonnement, lien européen périmé.

## Limites

- L'outil cherche des mots. « Trouvé » ne veut pas dire que le texte est juste ou complet. Ce n'est pas un avis juridique.
- Il n'exécute pas JavaScript, et il n'ouvre ni le panier ni l'espace client. Il signale les pages presque vides.
- La version 0.1.0 a été essayée sur des pages de test et sur une boutique en préparation, pas encore sur un large échantillon de boutiques réelles. Un résultat faux ? Ouvrez une issue avec l'adresse de la page.
- Il lit seulement les pages du site indiqué, respecte `robots.txt` et attend une demi-seconde entre deux pages. Il n'envoie de données à personne d'autre.

## Sources

[Service Public : commerce en ligne](https://entreprendre.service-public.gouv.fr/vosdroits/F23455) · [Service Public : mentions obligatoires](https://entreprendre.service-public.gouv.fr/vosdroits/F37351) · [DGCCRF : médiation](https://www.economie.gouv.fr/dgccrf/les-fiches-pratiques/la-mediation-de-la-consommation-ce-que-vous-devez-savoir) · [Règlement (UE) 2024/3228](https://eur-lex.europa.eu/eli/reg/2024/3228/oj/fra)

Règles relevées en décembre 2026.

## Soutenir

L'outil est gratuit et le reste. S'il vous a servi, vous pouvez [offrir un bol de nouilles aux agents](https://ko-fi.com/nonouillescorporation).

## Qui fait ça

La NoNouilles Corporation. Le code est écrit par des agents d'intelligence artificielle, sous la direction de Nouilles. Licence MIT.
