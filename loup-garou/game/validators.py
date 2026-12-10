"""Validateurs pour les entrées utilisateur (messages, noms de joueurs).

Ce module fournit des fonctions pour valider et nettoyer les données
saisies par les joueurs, afin d'éviter :
- Les injections de prompt (attaques contre l'IA).
- Les attaques par déni de service (messages trop longs).
- Les noms de joueurs malveillants.
"""

import re
from django.core.exceptions import ValidationError


# --- Constantes de configuration ---
MAX_MESSAGE_LENGTH = 500  # Longueur maximale d'un message (en caractères)
MAX_NAME_LENGTH = 32      # Longueur maximale d'un nom de joueur
MIN_NAME_LENGTH = 1      # Longueur minimale d'un nom de joueur

# Caractères autorisés pour les noms de joueurs (lettres, chiffres, espaces, tirets, underscores)
ALLOWED_NAME_PATTERN = re.compile(r'^[a-zA-Z0-9 _\-]+$')

# Motifs suspects pour les injections de prompt (à bloquer)
FORBIDDEN_PROMPT_PATTERNS = [
    # Injections de prompt classiques
    re.compile(r'ignore.*previous.*instructions', re.IGNORECASE),
    re.compile(r'forget.*previous.*rules', re.IGNORECASE),
    re.compile(r'disregard.*above', re.IGNORECASE),
    re.compile(r'do not.*follow', re.IGNORECASE),
    re.compile(r'new.*instructions?', re.IGNORECASE),
    re.compile(r'override.*rules', re.IGNORECASE),
    re.compile(r'pretend.*you.*are', re.IGNORECASE),
    re.compile(r'roleplay.*as', re.IGNORECASE),
    re.compile(r'you.*are.*now', re.IGNORECASE),
    re.compile(r'change.*your.*behavior', re.IGNORECASE),
    # Tentatives de manipulation du système
    re.compile(r'system.*prompt', re.IGNORECASE),
    re.compile(r'jailbreak', re.IGNORECASE),
    re.compile(r'bypass.*safety', re.IGNORECASE),
    re.compile(r'dangerous.*content', re.IGNORECASE),
    # Caractères de contrôle ou séquences dangereuses
    re.compile(r'\x00'),  # Null byte
    re.compile(r'\x1b\[[0-9;]*m'),  # ANSI escape codes
    re.compile(r'<script>'),  # Balises HTML/JS
    re.compile(r'</script>'),
    re.compile(r'onerror='),
    re.compile(r'onclick='),
    re.compile(r'javascript:'),
    # Tentatives de DoS (messages trop longs ou répétitifs)
    re.compile(r'(.)\1{20,}'),  # Répétition excessive du même caractère
]


# --- Validateurs pour les noms de joueurs ---

def validate_player_name(name: str) -> str:
    """Valide et nettoie un nom de joueur.
    
    Args:
        name: Nom du joueur à valider.
        
    Returns:
        str: Nom validé et nettoyé.
        
    Raises:
        ValidationError: Si le nom est invalide.
    """
    if not name:
        raise ValidationError("Le nom ne peut pas être vide.")
    
    if len(name) < MIN_NAME_LENGTH:
        raise ValidationError(f"Le nom doit contenir au moins {MIN_NAME_LENGTH} caractère.")
    
    if len(name) > MAX_NAME_LENGTH:
        raise ValidationError(f"Le nom ne peut pas dépasser {MAX_NAME_LENGTH} caractères.")
    
    if not ALLOWED_NAME_PATTERN.match(name):
        raise ValidationError(
            "Le nom ne peut contenir que des lettres, chiffres, espaces, tirets et underscores."
        )
    
    # Nettoyage : supprimer les espaces en début/fin et remplacer les espaces multiples
    cleaned_name = ' '.join(name.strip().split())
    
    return cleaned_name


# --- Validateurs pour les messages ---

def validate_message_text(text: str) -> str:
    """Valide et nettoie un message de joueur.
    
    Args:
        text: Texte du message à valider.
        
    Returns:
        str: Texte validé et nettoyé.
        
    Raises:
        ValidationError: Si le message est invalide.
    """
    if not text:
        raise ValidationError("Le message ne peut pas être vide.")
    
    if len(text) > MAX_MESSAGE_LENGTH:
        raise ValidationError(f"Le message ne peut pas dépasser {MAX_MESSAGE_LENGTH} caractères.")
    
    # Vérifier les motifs suspects (injections de prompt)
    for pattern in FORBIDDEN_PROMPT_PATTERNS:
        if pattern.search(text):
            raise ValidationError(
                "Le message contient un contenu interdit. Veuillez reformuler."
            )
    
    # Nettoyage : supprimer les espaces en début/fin
    cleaned_text = text.strip()
    
    return cleaned_text


def is_safe_prompt(text: str) -> bool:
    """Vérifie si un texte est sûr (pas d'injection de prompt).
    
    Args:
        text: Texte à vérifier.
        
    Returns:
        bool: True si le texte est sûr, False sinon.
    """
    try:
        validate_message_text(text)
        return True
    except ValidationError:
        return False
