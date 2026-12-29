from flask import Flask, render_template, request, jsonify
import requests
import re
import time

app = Flask(__name__)

DISCORD_API = "https://discord.com/api/v10"

def base_headers(token):
    return {
        "Authorization": token,
        "Content-Type": "application/json",
        "User-Agent": "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "X-Super-Properties": "eyJvcyI6IldpbmRvd3MiLCJicm93c2VyIjoiQ2hyb21lIiwiZGV2aWNlIjoiIiwic3lzdGVtX2xvY2FsZSI6InB0LUJSIiwiYnJvd3Nlcl91c2VyX2FnZW50IjoiTW96aWxsYS81LjAgKFdpbmRvd3MgTlQgMTAuMDsgV2luNjQ7IHg2NCkgQXBwbGVXZWJLaXQvNTM3LjM2IChLSFRNTCwgbGlrZSBHZWNrbykgQ2hyb21lLzEyMC4wLjAuMCBTYWZhcmkvNTM3LjM2IiwiYnJvd3Nlcl92ZXJzaW9uIjoiMTIwLjAuMC4wIiwib3NfdmVyc2lvbiI6IjEwIiwicmVmZXJyZXIiOiIiLCJyZWZlcnJpbmdfZG9tYWluIjoiIiwicmVmZXJyZXJfY3VycmVudCI6IiIsInJlZmVycmluZ19kb21haW5fY3VycmVudCI6IiIsInJlbGVhc2VfY2hhbm5lbCI6InN0YWJsZSIsImNsaWVudF9idWlsZF9udW1iZXIiOjI2NTQ4NiwiY2xpZW50X2V2ZW50X3NvdXJjZSI6bnVsbH0=",
    }


def extract_invite(raw):
    """Extrai código de convite de qualquer formato de link do Discord."""
    raw = raw.strip()
    m = re.search(r'(?:discord\.gg|discord\.com/invite)/([A-Za-z0-9\-]+)', raw)
    if m:
        return m.group(1)
    # se já for só o código
    if re.match(r'^[A-Za-z0-9\-]{4,20}$', raw):
        return raw
    return None


def get_user(token):
    r = requests.get(f"{DISCORD_API}/users/@me", headers=base_headers(token), timeout=10)
    return r.status_code, r.json()


def get_subscriptions(token):
    r = requests.get(f"{DISCORD_API}/users/@me/billing/subscriptions", headers=base_headers(token), timeout=10)
    if r.status_code == 200:
        return r.json()
    return []


def get_guild_boosting(token):
    """Retorna lista de guilds que a conta está dando boost."""
    r = requests.get(f"{DISCORD_API}/users/@me/guilds/premium/subscription-slots", headers=base_headers(token), timeout=10)
    if r.status_code == 200:
        return r.json()
    return []


def join_guild(token, invite_code):
    r = requests.post(
        f"{DISCORD_API}/invites/{invite_code}",
        headers=base_headers(token),
        json={},
        timeout=10,
    )
    return r.status_code, r.json()


def get_guild_info(token, guild_id):
    r = requests.get(f"{DISCORD_API}/guilds/{guild_id}", headers=base_headers(token), timeout=10)
    if r.status_code == 200:
        return r.json()
    return {}


def get_invite_info(invite_code):
    r = requests.get(f"{DISCORD_API}/invites/{invite_code}", timeout=10)
    if r.status_code == 200:
        return r.json()
    return {}


def boost_guild(token, guild_id, slot_ids):
    """Aplica boost nos slots especificados na guild."""
    payload = {"user_premium_guild_subscription_slot_ids": slot_ids}
    r = requests.put(
        f"{DISCORD_API}/guilds/{guild_id}/premium/subscriptions",
        headers=base_headers(token),
        json=payload,
        timeout=10,
    )
    return r.status_code, r.json() if r.content else {}


def get_available_slots(token):
    """Retorna slots disponíveis (sem boost aplicado ou expirado)."""
    r = requests.get(
        f"{DISCORD_API}/users/@me/guilds/premium/subscription-slots",
        headers=base_headers(token),
        timeout=10,
    )
    if r.status_code != 200:
        return []
    slots = r.json()
    # slot disponível: sem guild_id ou cooldown_ends_at já passou
    available = []
    now = time.time()
    for slot in slots:
        cooldown = slot.get("cooldown_ends_at")
        guild_id = slot.get("premium_guild_subscription", {}).get("guild_id") if slot.get("premium_guild_subscription") else None
        if not guild_id:
            available.append(slot["id"])
        # se tem cooldown mas já passou, também disponível
        # (na prática slots ocupados não são reaproveitáveis sem mover)
    return available


@app.route("/")
def index():
    return render_template("index.html")


@app.route("/api/boost", methods=["POST"])
def boost():
    body        = request.get_json(force=True)
    raw_tokens  = body.get("tokens", "")
    server_link = body.get("server_link", "").strip()
    qty         = int(body.get("quantity", 1))

    # parse tokens — separados por newline ou vírgula
    tokens = [t.strip() for t in re.split(r'[\n,]+', raw_tokens) if t.strip()]

    if not tokens:
        return jsonify({"error": "Nenhum token fornecido."}), 400

    invite_code = extract_invite(server_link)
    if not invite_code:
        return jsonify({"error": "Link de servidor inválido."}), 400

    # busca info do servidor antes de entrar
    invite_info = get_invite_info(invite_code)
    guild_id    = invite_info.get("guild", {}).get("id")
    guild_name  = invite_info.get("guild", {}).get("name", "Desconhecido")

    if not guild_id:
        return jsonify({"error": "Servidor não encontrado ou convite inválido."}), 400

    results = []

    for token in tokens:
        token_result = {
            "token_preview": token[:20] + "...",
            "username": "—",
            "status": None,
            "boosts_given": 0,
            "already_boosting": [],
            "errors": [],
        }

        # valida token
        user_status, user_data = get_user(token)
        if user_status == 401:
            token_result["status"] = "TOKEN_INVALID"
            results.append(token_result)
            continue

        tag = user_data.get("username", "?")
        disc = user_data.get("discriminator", "0")
        token_result["username"] = f"{tag}#{disc}" if disc != "0" else tag

        nitro_type = user_data.get("premium_type", 0)
        if not nitro_type:
            token_result["status"] = "NO_NITRO"
            results.append(token_result)
            continue

        # verifica slots atuais de boost
        all_slots_r = requests.get(
            f"{DISCORD_API}/users/@me/guilds/premium/subscription-slots",
            headers=base_headers(token),
            timeout=10,
        )
        all_slots = all_slots_r.json() if all_slots_r.status_code == 200 else []

        # classifica slots
        free_slots    = []
        active_boosts = []

        for slot in all_slots:
            sub = slot.get("premium_guild_subscription")
            if sub and sub.get("guild_id"):
                boosting_guild_id = sub["guild_id"]
                # pega nome do servidor que está recebendo boost
                guild_info = get_guild_info(token, boosting_guild_id)
                cooldown   = sub.get("ended_at") or slot.get("cooldown_ends_at")
                active_boosts.append({
                    "guild_id":   boosting_guild_id,
                    "guild_name": guild_info.get("name", boosting_guild_id),
                    "guild_invite": f"https://discord.gg/{boosting_guild_id}",  # fallback
                    "cooldown_ends_at": cooldown,
                })
            else:
                free_slots.append(slot["id"])

        if active_boosts and not free_slots:
            token_result["status"] = "ALREADY_BOOSTING"
            token_result["already_boosting"] = active_boosts
            results.append(token_result)
            continue

        # entra no servidor se precisar
        join_status, join_data = join_guild(token, invite_code)
        if join_status not in (200, 201, 204):
            # 400 pode ser porque já está no servidor
            if join_status != 400:
                token_result["errors"].append(f"Falha ao entrar no servidor: HTTP {join_status}")

        # aplica boosts com os slots disponíveis
        slots_to_use = free_slots[:qty]
        if not slots_to_use:
            token_result["status"] = "NO_SLOTS"
            token_result["errors"].append("Nenhum slot livre disponível.")
            results.append(token_result)
            continue

        boost_status, boost_data = boost_guild(token, guild_id, slots_to_use)

        if boost_status in (200, 201, 204):
            token_result["status"]      = "SUCCESS"
            token_result["boosts_given"] = len(slots_to_use)
        else:
            msg = boost_data.get("message", f"HTTP {boost_status}")
            # código 30035 = já deu boost nessa guild com esses slots
            if boost_status == 400 and boost_data.get("code") == 30035:
                token_result["status"] = "ALREADY_BOOSTING_THIS"
                token_result["already_boosting"] = active_boosts
            else:
                token_result["status"] = "BOOST_FAILED"
                token_result["errors"].append(msg)

        results.append(token_result)

    return jsonify({
        "guild_id":   guild_id,
        "guild_name": guild_name,
        "results":    results,
    })


if __name__ == "__main__":
    app.run(debug=True)
