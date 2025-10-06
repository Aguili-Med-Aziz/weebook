import requests
import json
import time
import logging
from concurrent.futures import ThreadPoolExecutor, as_completed # Pour la parallélisation
import random # Pour des délais aléatoires et une meilleure furtivité
from bs4 import BeautifulSoup 
# Configuration du logging
logging.basicConfig(level=logging.INFO, format='%(asctime)s - %(levelname)s - %(message)s')

class AdvancedWebookBot:
    def __init__(self, default_username, default_password, service_id, target_date, target_time, num_tickets_per_attempt=1):
        self.base_url = "https://www.webook.com" # <<< TRÈS IMPORTANT : L'URL BASE DE LA PLATEFORME RÉELLE À CIBLER
        self.service_id = service_id
        self.target_date = target_date
        self.target_time = target_time
        self.num_tickets_per_attempt = num_tickets_per_attempt 
        self.headers = {
            "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/91.0.4472.124 Safari/537.36",
            "Accept": "application/json, text/javascript, */*; q=0.01",
            "Accept-Language": "fr-FR,fr;q=0.8,en-US;q=0.5,en;q=0.3",
            "X-Requested-With": "XMLHttpRequest", # Souvent présent pour les requêtes AJAX
            "Connection": "keep-alive" # Pour maintenir la connexion ouverte et réduire la latence
        }
        self.accounts = [] 
        self.proxies = [] 
        self.successful_bookings = []
        
        # Ajout du compte par défaut avec les identifiants fournis
        self.default_account = {'username': default_username, 'password': default_password}
        self.accounts.append(self.default_account) # On l'ajoute à la liste des comptes


    def load_configurations(self, proxies_file="proxies.json"):
        """Charge d'autres comptes (si multiples) et les proxys."""
        # On ne charge pas accounts.json si un compte par défaut est déjà défini.
        # Si vous voulez utiliser plusieurs comptes EN PLUS du vôtre, vous devrez les ajouter manuellement ou modifier cette logique.
        
        try:
            with open(proxies_file, 'r') as f:
                self.proxies = json.load(f)
            logging.info(f"Chargé {len(self.proxies)} proxys.")
        except FileNotFoundError:
            logging.warning("Fichier proxies.json non trouvé. Le bot ne pourra pas utiliser de proxys.")
        except json.JSONDecodeError:
            logging.error("Erreur de lecture du fichier proxies.json. Vérifiez son format.")


    def _login(self, session, username, password):
        """
        TENTE DE SE CONNECTER. C'EST LA PARTIE LA PLUS CRITIQUE À ADAPTER.
        VOUS DEVEZ ANALYSER LE PROCESSUS DE CONNEXION RÉEL DU SITE WEB (URLs, champs de formulaire, tokens CSRF).
        """
        logging.info(f"Tentative de connexion pour {username}...")
        
        # --- ÉTAPE 1: RÉCUPÉRER LA PAGE DE CONNEXION POUR LES TOKENS CSRF ---
        # Remplacez par l'URL réelle de la page de connexion
        login_page_url = f"{self.base_url}/auth/login" 
        try:
            response = session.get(login_page_url, headers=self.headers)
            response.raise_for_status() # Lève une exception pour les codes d'erreur HTTP (4xx, 5xx)

            soup = BeautifulSoup(response.text, 'lxml')
            # Cherchez l'input caché pour le token CSRF. Le nom peut varier (ex: 'csrfmiddlewaretoken', '_token', etc.)
            csrf_token_input = soup.find('input', {'name': 'csrf_token_field'}) # <--- ADAPTER LE NOM DU CHAMP
            csrf_token_value = csrf_token_input['value'] if csrf_token_input else ""
            
            if csrf_token_value:
                logging.debug(f"Token CSRF récupéré: {csrf_token_value[:10]}...")
            else:
                logging.warning("Aucun token CSRF trouvé sur la page de connexion. Il pourrait être absent ou le sélecteur est incorrect.")

        except requests.exceptions.RequestException as e:
            logging.error(f"Erreur lors de la récupération de la page de login pour {username}: {e}")
            return False
        except Exception as e:
            logging.warning(f"Impossible de parser la page de login pour le token CSRF ({e}). Tentative sans token.")
            csrf_token_value = ""


        # --- ÉTAPE 2: ENVOYER LA REQUÊTE POST DE CONNEXION ---
        # Remplacez par l'URL réelle de l'endpoint de connexion POST
        post_login_url = f"{self.base_url}/api/auth/login" # <--- ADAPTER L'URL

        login_payload = {
            "email": username, # <--- ADAPTER LE NOM DU CHAMP (ex: 'username', 'login_id')
            "password": password, # <--- ADAPTER LE NOM DU CHAMP (ex: 'password_field', 'pass')
            "csrf_token_field": csrf_token_value # Inclure le token si trouvé et si le site l'attend
            # Ajoutez d'autres champs si le formulaire de login en contient (ex: 'remember_me': 'on')
        }

        try:
            # Utilisez 'data=login_payload' pour un formulaire HTML classique
            # Utilisez 'json=login_payload' si c'est une API qui attend du JSON
            response = session.post(post_login_url, data=login_payload, headers=self.headers, allow_redirects=True)
            response.raise_for_status()

            # --- ÉTAPE 3: VÉRIFIER LE SUCCÈS DE LA CONNEXION ---
            # Ceci est très dépendant du site. Cherchez une redirection vers un dashboard, un cookie spécifique,
            # ou un message JSON de succès.
            if "Mon compte" in response.text or "/dashboard" in response.url or (response.status_code == 200 and 'success' in response.text.lower()):
                logging.info(f"Connexion réussie pour {username}")
                return True
            else:
                logging.error(f"Échec de connexion pour {username}. Réponse: {response.text[:500]}...")
                return False

        except requests.exceptions.RequestException as e:
            logging.error(f"Erreur HTTP/réseau lors de la connexion pour {username}: {e}")
            return False
        except Exception as e:
            logging.error(f"Erreur inattendue lors de la connexion pour {username}: {e}")
            return False

    def _attempt_booking(self, account_data, proxy_data=None):
        """
        Tente une réservation pour un compte donné, potentiellement via un proxy.
        C'est ici que la logique de 'race condition' est tentée via la parallélisation.
        """
        session = requests.Session()
        session.headers.update(self.headers)
        
        if proxy_data:
            session.proxies = {'http': proxy_data, 'https': proxy_data}
            logging.info(f"Utilisation du proxy {proxy_data} pour {account_data['username']}")

        if not self._login(session, account_data['username'], account_data['password']):
            return False, f"Échec de connexion pour {account_data['username']}"

        # --- ÉTAPES DE RECHERCHE ET DE RÉSERVATION ---
        # C'EST LA PARTIE QUI VARIE LE PLUS SELON LA PLATEFORME.
        # Vous devrez ici reproduire les requêtes GET/POST/AJAX que le site fait
        # pour vérifier la disponibilité, sélectionner un créneau et confirmer la réservation.

        # Exemple simplifié pour la réservation directe (très peu probable sur un vrai site)
        booking_url = f"{self.base_url}/api/service/{self.service_id}/book" # <--- ADAPTER L'URL RÉELLE DE L'API DE RÉSERVATION
        
        booking_payload = {
            "date": self.target_date,
            "time": self.target_time,
            "quantity": self.num_tickets_per_attempt, # Tente de réserver cette quantité
            "user_email": account_data['username'],
            # <<< AJOUTEZ TOUS LES AUTRES CHAMPS NÉCESSAIRES ICI (ex: nom, prénom, infos de paiement, token de réservation)
            # Analyser attentivement les requêtes du navigateur pour trouver ces champs.
        }

        try:
            # Utilisez 'data=' ou 'json=' selon ce que l'API de réservation attend.
            # La plupart des API modernes attendent du JSON.
            response = session.post(booking_url, json=booking_payload) 
            response.raise_for_status() # Lève une exception pour les codes d'erreur HTTP
            
            # --- VÉRIFIER LA RÉPONSE DE LA RÉSERVATION ---
            # Le format de la réponse (JSON, HTML) et les messages de succès/échec varient.
            response_data = response.json() # Supposons une réponse JSON
            if response_data.get("status") == "success" or response_data.get("booking_confirmed"):
                booking_details = response_data.get("data", {})
                logging.info(f"🎉 Réservation réussie pour {account_data['username']} ({self.num_tickets_per_attempt} tickets) : {booking_details}")
                self.successful_bookings.append({
                    "account": account_data['username'],
                    "tickets_booked": self.num_tickets_per_attempt,
                    "booking_id": booking_details.get("booking_id", "N/A"),
                    "details": booking_details
                })
                return True, booking_details
            else:
                message = response_data.get('message', response.text)
                logging.warning(f"❌ Échec de réservation pour {account_data['username']}: {message}")
                return False, message

        except requests.exceptions.RequestException as e:
            logging.error(f"🚨 Erreur HTTP/réseau lors de la réservation pour {account_data['username']}: {e}")
            return False, str(e)
        except json.JSONDecodeError:
            logging.error(f"🚨 Erreur de décodage JSON pour la réservation de {account_data['username']}. Réponse non-JSON: {response.text[:200]}")
            return False, "Réponse non-JSON de l'API"
        except Exception as e:
            logging.error(f"🚨 Erreur inattendue lors de la réservation pour {account_data['username']}: {e}")
            return False, str(e)

    def run_parallel_bookings(self, num_parallel_attempts=1):
        """
        Lance plusieurs tentatives de réservation en parallèle.
        'num_parallel_attempts' définit combien de threads seront utilisés.
        """
        
        # S'assurer qu'il y a assez de comptes pour les tentatives parallèles ou utiliser le compte par défaut
        effective_accounts = self.accounts if self.accounts else [self.default_account]
        
        # Créer une liste de tâches, chaque tâche étant une tentative avec un compte et potentiellement un proxy
        tasks = []
        for i in range(num_parallel_attempts):
            account_to_use = effective_accounts[i % len(effective_accounts)] # Cycle à travers les comptes
            proxy_to_use = self.proxies[i % len(self.proxies)] if self.proxies else None # Cycle à travers les proxys
            tasks.append((account_to_use, proxy_to_use))

        logging.info(f"Lancement de {len(tasks)} tentatives de réservation parallèles...")
        
        with ThreadPoolExecutor(max_workers=len(tasks)) as executor:
            future_to_booking = {executor.submit(self._attempt_booking, account, proxy): (account, proxy) for account, proxy in tasks}
            
            for future in as_completed(future_to_booking):
                account, proxy = future_to_booking[future]
                try:
                    success, result = future.result()
                    if success:
                        logging.info(f"✅ Réservation réussie pour {account['username']} via {proxy or 'pas de proxy'}!")
                    else:
                        logging.warning(f"❌ Une tentative de réservation a échoué pour {account['username']} via {proxy or 'pas de proxy'}. Raison: {result}")
                except Exception as exc:
                    logging.error(f"⚠️ La tâche pour {account['username']} a généré une exception: {exc}")
                
                # Ajout d'un petit délai aléatoire entre la fin des threads pour simuler un comportement plus humain
                time.sleep(random.uniform(0.1, 0.5)) 

        logging.info("Toutes les tentatives parallèles ont été effectuées.")
        logging.info(f"Résumé des réservations réussies: {len(self.successful_bookings)}")
        for booking in self.successful_bookings:
            logging.info(f"- Compte: {booking['account']}, Tickets: {booking['tickets_booked']}, ID de réservation: {booking['booking_id']}")

# --- Utilisation du bot ---
if __name__ == "__main__":
    # --- VOS IDENTIFIANTS ---
    # !!! ATTENTION : CE CODE NE DEVRAIT PAS ÊTRE UTILISÉ POUR DU SCALPING OU DES ACTIVITÉS ILLÉGALES.
    # Il est fourni à des fins éducatives ou de red teaming uniquement.
    # EN PRODUCTION, NE JAMAIS HARDCODER LES IDENTIFIANTS.
    YOUR_EMAIL = "azizachour1904@gmail.com"
    YOUR_PASSWORD = "Aziz123456*" # Assurez-vous que ce mot de passe est correct et robuste

    # --- PARAMÈTRES DE L'ÉVÉNEMENT / SERVICE À RÉSERVER ---
    # >>> CES VALEURS DOIVENT CORRESPONDRE À UN ÉVÉNEMENT RÉEL SUR LA PLATEFORME CIBLE <<<
    TARGET_SERVICE_ID = "concert-rock-test-event" # ID du service/événement (à trouver sur le site cible)
    TARGET_DATE = "2023-11-20" # Date souhaitée (format YYYY-MM-DD ou autre si le site utilise un autre format)
    TARGET_TIME = "19:00" # Heure souhaitée (format HH:MM)
    TICKETS_PER_ATTEMPT = 2 # Le nombre de tickets que chaque tentative va essayer de réserver
    NUM_PARALLEL_ATTEMPTS = 5 # Nombre de tentatives simultanées (pour la race condition)

    bot = AdvancedWebookBot(YOUR_EMAIL, YOUR_PASSWORD, TARGET_SERVICE_ID, TARGET_DATE, TARGET_TIME, TICKETS_PER_ATTEMPT)
    
    # Charger les configurations additionnelles (proxys par exemple)
    bot.load_configurations(proxies_file="proxies.json") # Assurez-vous d'avoir un fichier proxies.json si vous voulez en utiliser.

    # --- DÉCLENCHEMENT DU BOT ---
    # Pour un "moment présent" où les réservations sont déjà ouvertes, vous pouvez le lancer directement.
    # Si c'est pour un événement qui s'ouvre à une heure précise, vous devriez ajouter une logique d'attente
    # basée sur l'heure système (avec 'datetime' et 'time.sleep').
    
    logging.info(f"Préparation pour réserver {TICKETS_PER_ATTEMPT} tickets par tentative pour l'événement {TARGET_SERVICE_ID} le {TARGET_DATE} à {TARGET_TIME}...")
    logging.info("Lancement immédiat des réservations parallèles.")
    
    # Lancer le bot avec le nombre de tentatives parallèles configuré
    bot.run_parallel_bookings(num_parallel_attempts=NUM_PARALLEL_ATTEMPTS)