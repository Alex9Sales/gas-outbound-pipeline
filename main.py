"""
Gas Outbound Pipeline — Friday + Retell + Supabase + Slack
Liga p/ clientes inativos 35d+, recebe resultado, envia p/ Alex no Slack.
"""

import os, json, threading
from flask import Flask, request, jsonify
from dotenv import load_dotenv

# ─── CONFIG ───────────────────────────────────────────────────────────────

load_dotenv()

RETELL_API_KEY    = os.getenv('RETELL_API_KEY')           # key_8f6923d588613e7214f6ef960b47
RETELL_CREATE_URL = os.getenv('RETELL_CREATE_CALL_URL')   # https://api.retellai.com/v2/create-phone-call
RETELL_NUMBER     = os.getenv('RETELL_PHONE_NUMBER')      # +556523980055

SUPABASE_URL      = os.getenv('SUPABASE_URL')             # https://ocoqpunioqigiugocfkt.supabase.co
SUPABASE_EMAIL    = os.getenv('SUPABASE_EMAIL')           # salesservicostecnologia@gmail.com
SUPABASE_PASSWORD = os.getenv('SUPABASE_PASSWORD')       # 123456@
ANON_KEY          = os.getenv('SUPABASE_ANON_KEY')

SLACK_BOT_TOKEN   = os.getenv('SLACK_BOT_TOKEN')
SLACK_CHANNEL_ID   = os.getenv('SLACK_CHANNEL_ID')        # DM c/ Alex — U0B06JKG02Y
ALEX_USER_ID       = os.getenv('ALEX_USER_ID')             # U0B06JKG02Y

DAYS_INACTIVE      = int(os.getenv('DAYS_INACTIVE', 35))
PORT               = int(os.getenv('PORT', 3001))

app = Flask(__name__)

# ─── STATE ────────────────────────────────────────────────────────────────

# call_sid → { customer_id, customer_name, phone, address, product, expected_value, sale_data }
pending_calls = {}

# customer_phone → sale_data (awaiting approval)
pending_approvals = {}

# ─── SUPABASE AUTH ────────────────────────────────────────────────────────

import urllib.request

def supabase_login():
    payload = json.dumps({"email": SUPABASE_EMAIL, "password": SUPABASE_PASSWORD}).encode()
    req = urllib.request.Request(
        f"{SUPABASE_URL}/auth/v1/token?grant_type=password",
        data=payload,
        headers={"apikey": ANON_KEY, "content-type": "application/json"},
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode())["access_token"]

def supabase_rpc(rpc_name, data, token):
    payload = json.dumps(data).encode()
    req = urllib.request.Request(
        f"{SUPABASE_URL}/rest/v1/rpc/{rpc_name}",
        data=payload,
        headers={
            "apikey": ANON_KEY,
            "authorization": f"Bearer {token}",
            "content-type": "application/json"
        },
        method="POST"
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode())

def supabase_get(endpoint, token, params=""):
    url = f"{SUPABASE_URL}/rest/v1/{endpoint}"
    if params: url += "?" + params
    req = urllib.request.Request(
        url,
        headers={"apikey": ANON_KEY, "authorization": f"Bearer {token}"}
    )
    with urllib.request.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode())

def get_products(token):
    return supabase_get("ai_products_inventory", token, "select=*")

# ─── SLACK ────────────────────────────────────────────────────────────────

import urllib.request as _urllib

def slack_send(text, channel_id=None, thread_ts=None):
    payload = {
        "channel": channel_id or SLACK_CHANNEL_ID,
        "text": text,
        "unfurl_links": False
    }
    if thread_ts:
        payload["thread_ts"] = thread_ts

    data = json.dumps(payload).encode()
    req = _urllib.Request(
        "https://slack.com/api/chat.postMessage",
        data=data,
        headers={"Authorization": f"Bearer {SLACK_BOT_TOKEN}", "Content-Type": "application/json"},
        method="POST"
    )
    with _urllib.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode())

def slack_upload_file(channel_id, filename, content, title=""):
    from urllib.parse import quote
    boundary = "----SlackBoundary$(python -c 'import uuid; print(uuid.uuid4())')"
    body = f"--{boundary}\r\nContent-Disposition: form-data; name=\"channels\r\n\r\n{channel_id}\r\n"
    body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"filename\"\r\n\r\n{filename}\r\n"
    body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"title\"\r\n\r\n{title}\r\n"
    body += f"--{boundary}\r\nContent-Disposition: form-data; name=\"file\"; filename=\"{filename}\"\r\nContent-Type: text/plain\r\n\r\n"
    body_bytes = body.encode() + content + f"\r\n--{boundary}--\r\n".encode()

    req = _urllib.Request(
        "https://slack.com/api/files.upload",
        data=body_bytes,
        headers={
            "Authorization": f"Bearer {SLACK_BOT_TOKEN}",
            "Content-Type": f"multipart/form-data; boundary={boundary}"
        },
        method="POST"
    )
    with _urllib.urlopen(req, timeout=15) as resp:
        return json.loads(resp.read().decode())

# ─── RETELL ───────────────────────────────────────────────────────────────

def retell_create_call(to_number, customer_id, customer_name, phone,
                       address, neighborhood, product_id, product_name,
                       quantity, unit_price, payment_method):
    """
    POST https://api.retellai.com/v2/create-phone-call
    """
    payload = {
        "from": RETELL_NUMBER,
        "to": to_number,
        "agent_id": os.getenv('RETELL_AGENT_ID', ''),  # preenchido depois
        "metadata": {
            "customer_id": customer_id,
            "customer_name": customer_name,
            "phone": phone,
            "address": address or "",
            "neighborhood": neighborhood or "",
            "product_id": product_id or "",
            "product_name": product_name or "",
            "quantity": str(quantity),
            "unit_price": str(unit_price),
            "payment_method": payment_method
        }
    }

    data = json.dumps(payload).encode()
    req = _urllib.Request(
        RETELL_CREATE_URL,
        data=data,
        headers={
            "Authorization": f"Bearer {RETELL_API_KEY}",
            "Content-Type": "application/json"
        },
        method="POST"
    )
    with _urllib.urlopen(req, timeout=20) as resp:
        result = json.loads(resp.read().decode())
        print(f"[RETELL] call created: {result.get('call_id', 'N/A')}")
        return result

# ─── PIPELINE ─────────────────────────────────────────────────────────────

def get_inactive_customers(token, days=35):
    return supabase_rpc("ai_inactive_customers", {"p_days": days}, token)

def format_currency(v):
    return f"R$ {v:,.2f}".replace(".", "X").replace(",", ".").replace("X", ",")

def detect_sale_outcome(transcript, call_duration=None):
    """
    Analisa transcrição e decide se houve venda.
    Returns: "venda" | "interesse" | "sem_interesse" | "sem_resposta"
    """
    if not transcript:
        return "sem_resposta"

    t = transcript.lower()

    # Sinais de venda
    venda_keywords = ["quero", "preciso", "faz um", "pode fazer", "vai ser",
                     "sim", "chama ele", "marca", "podevim", "endereço",
                     "mesmo", "já vem", "vem cá", "pode trazer"]
    # Bloqueios
    nao_keywords = ["não", "nao", "tá", "deixa", "depois", "mais tarde",
                    "não preciso", "não quero", "não hoje", "depois a gente"]

    has_venda = any(k in t for k in venda_keywords)
    has_nao = any(k in t for k in nao_keywords)

    # Lógica simples
    if has_venda and not has_nao:
        return "venda"
    elif has_nao and not has_venda:
        return "sem_interesse"
    elif "talvez" in t or "ver" in t or "depois" in t:
        return "interesse"
    else:
        return "sem_resposta"

def build_sale_summary(call_data, transcript, outcome):
    """Monta mensagem de resumo da venda p/ Slack."""
    meta = call_data.get("metadata", {})
    valor = float(meta.get("unit_price", 0)) * int(meta.get("quantity", 1))

    linhas = [
        "🔥 *VENDA CAPTADA POR LIGAÇÃO IA — AGUARDANDO APROVAÇÃO*",
        "",
        f"*Cliente:* {meta.get('customer_name', 'N/A')}",
        f"*Telefone:* {meta.get('phone', 'N/A')}",
        f"*Endereço:* {meta.get('address', 'N/A')}",
        f"*Bairro:* {meta.get('neighborhood', 'N/A')}",
        f"*Produto:* {meta.get('product_name', 'N/A')} × {meta.get('quantity', '1')}",
        f"*Valor:* {format_currency(valor)}",
        f"*Pagamento:* {meta.get('payment_method', 'N/A')}",
        "",
        "*Resumo da conversa:*",
    ]

    if transcript:
        linhas.append(f"> {transcript[:500]}")
    else:
        linhas.append("> (sem transcrição)")

    linhas += [
        "",
        f"*Outcome:* `{outcome}`",
        "",
        "▶️ `APROVAR` — lancar venda no sistema",
        "🔍 `REVISAR` — marcar revisao humana",
        "❌ `RECUSAR` — descartar oportunidade"
    ]

    return "\n".join(linhas)

def send_sale_for_approval(call_sid, call_data, transcript, outcome):
    """Envia venda captada pro Slack de Alex."""
    summary = build_sale_summary(call_data, transcript, outcome)
    result = slack_send(summary)

    if result.get("ok"):
        ts = result.get("ts")
        pending_approvals[call_sid] = {
            "slack_ts": ts,
            "call_data": call_data,
            "outcome": outcome,
            "transcript": transcript
        }
        print(f"[SLACK] Sale sent for approval, ts={ts}")
        return ts
    else:
        print(f"[SLACK] Error: {result}")
        return None

# ─── SUPABASE WRITE ───────────────────────────────────────────────────────

def register_sale_in_supabase(call_data, outcome):
    """Lança venda no sistema após Alex aprovar."""
    token = supabase_login()
    meta = call_data.get("metadata", {})

    # Buscar customer_id pelo nome/telefone
    customers = supabase_rpc("ai_find_customer", {
        "p_name": meta.get("customer_name"),
        "p_phone": meta.get("phone", "").replace("+", "").replace(" ", "").replace("-", "")
    }, token)

    customer_id = None
    if customers and len(customers) > 0:
        customer_id = customers[0].get("id")
    else:
        # Criar cliente
        new_cust = supabase_rpc("ai_create_customer", {
            "p_name": meta.get("customer_name"),
            "p_phone": meta.get("phone", "").replace("+", "").replace(" ", "").replace("-", ""),
            "p_neighborhood": meta.get("neighborhood", ""),
            "p_address": meta.get("address", "")
        }, token)
        if new_cust and "id" in new_cust:
            customer_id = new_cust["id"]

    if not customer_id:
        print("[PIPELINE] Could not find or create customer")
        return None

    # Product lookup
    products = get_products(token)
    product_id = meta.get("product_id")
    if not product_id:
        for p in products:
            if meta.get("product_name", "").lower() in p.get("name", "").lower():
                product_id = p.get("id")
                break

    if not product_id:
        print("[PIPELINE] Product not found")
        return None

    unit_price = float(meta.get("unit_price", 0))
    quantity = int(meta.get("quantity", 1))

    # Payment
    pm = meta.get("payment_method", "pix")
    payment = {"payment_method": pm, "amount": unit_price * quantity, "fee_amount": 0, "net_amount": unit_price * quantity}
    if pm == "cartao_credito":
        payment["fee_amount"] = round(unit_price * quantity * 0.039, 2)
        payment["net_amount"] = unit_price * quantity - payment["fee_amount"]

    sale = supabase_rpc("ai_register_sale", {
        "p_customer_id": customer_id,
        "p_customer_name": meta.get("customer_name"),
        "p_items": [{"product_id": product_id, "quantity": quantity, "unit_price": unit_price}],
        "p_payments": [payment],
        "p_sale_channel": "agente_ligacao",
        "p_sale_channel_label": "Agente / Ligacao",
        "p_status": "novo_pedido",
        "p_delivery_neighborhood": meta.get("neighborhood", ""),
        "p_delivery_notes": f"Ligacao IA — {outcome}"
    }, token)

    print(f"[PIPELINE] Sale registered: {sale}")
    return sale

# ─── FLASK ROUTES ─────────────────────────────────────────────────────────

@app.route('/health', methods=['GET'])
def health():
    return jsonify({"status": "ok", "service": "gas-outbound-pipeline", "v": "1.0.0"})

@app.route('/webhook/retell', methods=['POST'])
def retell_webhook():
    """
    Recebe resultado de chamada da Retell.
    POST https://sip.retellai.com/inbound → n8n → /webhook/retell
    """
    data = request.json or {}
    print(f"[RETELL WH] Received: {json.dumps(data, indent=2)[:500]}")

    call_sid  = data.get("call_id") or data.get("callSid")
    metadata  = data.get("metadata", {})
    transcript = data.get("transcript", "") or data.get("message", "")
    status    = data.get("status", "")

    if not call_sid:
        return jsonify({"error": "no call_id"}), 400

    # Analisa resultado
    outcome = detect_sale_outcome(transcript)
    print(f"[RETELL WH] call={call_sid} outcome={outcome}")

    if outcome == "venda":
        # Recupera dados salvos
        call_data = pending_calls.get(call_sid, {})
        if not call_data and metadata:
            call_data = {"metadata": metadata}

        ts = send_sale_for_approval(call_sid, call_data, transcript, outcome)
        return jsonify({"status": "received", "outcome": outcome, "ts": ts})

    elif outcome in ("interesse", "sem_interesse"):
        summary = (
            f"📋 *Resultado da Ligação*\n\n"
            f"*Cliente:* {metadata.get('customer_name', 'N/A')}\n"
            f"*Telefone:* {metadata.get('phone', 'N/A')}\n"
            f"*Outcome:* `{outcome}`\n"
            f"*Transcrição:* {transcript[:300] if transcript else 'N/A'}"
        )
        slack_send(summary)
        return jsonify({"status": "received", "outcome": outcome})

    # sem_resposta ou outro
    return jsonify({"status": "received", "outcome": outcome})

@app.route('/webhook/slack', methods=['POST'])
def slack_webhook():
    """
    Recebe comandos do Slack (APROVAR, REVISAR, RECUSAR).
    Configure no Slack: Events API → request URL = https://seu-dominio/webhook/slack
    """
    data = request.json or {}
    print(f"[SLACK WH] {json.dumps(data, indent=2)[:500]}")

    # Slack events API challenge
    if data.get("type") == "url_verification":
        return jsonify({"challenge": data.get("challenge")})

    # Ignore messages from bots
    if data.get("event", {}).get("subtype") == "bot_message":
        return jsonify({"ok": True})

    event = data.get("event", {})
    text  = event.get("text", "").strip().upper()
    user  = event.get("user")

    if user == ALEX_USER_ID and text in ("APROVAR", "REVISAR", "RECUSAR"):
        # Encontrar pending approval mais recente
        if not pending_approvals:
            slack_send("⚠️ Nenhuma venda pendente de aprovação.")
            return jsonify({"ok": True})

        # Usa o último call_sid
        call_sid, approval_data = list(pending_approvals.items())[-1]
        call_data = approval_data["call_data"]
        outcome   = approval_data["outcome"]
        ts        = approval_data["slack_ts"]
        meta      = call_data.get("metadata", {})

        if text == "APROVAR":
            sale = register_sale_in_supabase(call_data, outcome)
            if sale:
                msg = (
                    f"✅ *VENDA APROVADA E LANCADA*\n\n"
                    f"*Cliente:* {meta.get('customer_name')}\n"
                    f"*Produto:* {meta.get('product_name')} × {meta.get('quantity')}\n"
                    f"*Valor:* R$ {float(meta.get('unit_price', 0)) * int(meta.get('quantity', 1)):.2f}\n"
                    f"*ID Venda:* {sale.get('id', 'N/A')}"
                )
                slack_send(msg, thread_ts=ts)
                slack_send(f"💰 Nova venda registrada: {meta.get('customer_name')} | {meta.get('product_name')} | R$ {float(meta.get('unit_price', 0)) * int(meta.get('quantity', 1)):.2f}")
            else:
                slack_send("❌ Erro ao registrar venda no sistema. Verifique o log.", thread_ts=ts)

        elif text == "REVISAR":
            slack_send("🔍 Marcado para *revisão humana*. Você será notificado quando precisar.", thread_ts=ts)
            # Move no CRM se possível
            try:
                token = supabase_login()
                supabase_rpc("ai_move_crm_lead", {
                    "p_lead_id": call_data.get("crm_lead_id", ""),
                    "p_stage": "revisao_humana",
                    "p_note": f"Ligacao IA: {outcome} — {meta.get('transcript', '')[:200]}"
                }, token)
            except Exception as e:
                print(f"[REVISAR] CRM error: {e}")

        elif text == "RECUSAR":
            slack_send("❌ Oportunidade recusada/arquivada.", thread_ts=ts)
            pending_approvals.pop(call_sid, None)

        # Limpa do pending
        pending_approvals.pop(call_sid, None)

    return jsonify({"ok": True})

@app.route('/call/<customer_id>', methods=['POST'])
def trigger_call(customer_id):
    """
    GET /call/<customer_id> — Força uma ligação pra um cliente específico.
    Usa query param ?phone= para especificar telefone override.
    """
    token = supabase_login()

    # Busca cliente
    customers = supabase_rpc("ai_find_customer", {"p_customer_id": customer_id}, token)
    if not customers:
        return jsonify({"error": "cliente nao encontrado"}), 404

    cust = customers[0]

    phone      = request.args.get("phone") or cust.get("phone", "")
    product_id = request.args.get("product_id") or cust.get("preferred_product_id", "") or ""
    quantity   = int(request.args.get("quantity") or 1)
    payment    = request.args.get("payment_method") or "pix"

    if not phone:
        return jsonify({"error": "sem telefone"}), 400

    # Products
    products = get_products(token)
    product_name = ""
    unit_price = 0

    if product_id:
        for p in products:
            if p.get("id") == product_id:
                product_name = p.get("name", "")
                unit_price   = float(p.get("sale_price", 0))
                break
    else:
        # Default: primeiro produto
        if products:
            product_name = products[0].get("name", "")
            unit_price   = float(products[0].get("sale_price", 0))
            product_id   = products[0].get("id", "")

    call_data = {
        "metadata": {
            "customer_id":   cust.get("id"),
            "customer_name": cust.get("name"),
            "phone":         phone,
            "address":       cust.get("address", ""),
            "neighborhood":  cust.get("neighborhood", ""),
            "product_id":    product_id,
            "product_name":  product_name,
            "quantity":      str(quantity),
            "unit_price":    str(unit_price),
            "payment_method": payment
        }
    }

    result = retell_create_call(
        to_number=phone,
        customer_id=cust.get("id"),
        customer_name=cust.get("name"),
        phone=phone,
        address=cust.get("address", ""),
        neighborhood=cust.get("neighborhood", ""),
        product_id=product_id,
        product_name=product_name,
        quantity=quantity,
        unit_price=unit_price,
        payment_method=payment
    )

    call_id = result.get("call_id")
    if call_id:
        pending_calls[call_id] = call_data

    return jsonify({"status": "ok", "call_id": call_id, "customer": cust.get("name")})

@app.route('/batch-call', methods=['POST'])
def batch_call():
    """
    POST /batch-call — Liga pra todos clientes inativos 35d+ que ainda nao foram chamados hoje.
    Body: { "dry_run": true|false }
    """
    token = supabase_login()
    data  = request.json or {}
    dry   = data.get("dry_run", False)

    customers = get_inactive_customers(token, DAYS_INACTIVE)
    if not customers:
        return jsonify({"message": "nenhum cliente inativo", "count": 0})

    results = []
    for cust in customers[:20]:  # max 20 por vez
        phone = cust.get("phone", "")
        if not phone:
            continue

        product_id   = cust.get("preferred_product_id", "")
        unit_price   = float(cust.get("last_price", 0)) or 0
        product_name = cust.get("last_product", "")
        quantity     = 1

        if dry:
            results.append({"name": cust.get("name"), "phone": phone, "last_purchase": cust.get("last_purchase_date"), "action": "WOULD CALL"})
            continue

        try:
            result = retell_create_call(
                to_number=phone,
                customer_id=cust.get("id"),
                customer_name=cust.get("name"),
                phone=phone,
                address=cust.get("address", ""),
                neighborhood=cust.get("neighborhood", ""),
                product_id=product_id,
                product_name=product_name,
                quantity=quantity,
                unit_price=unit_price,
                payment_method="pix"
            )
            call_id = result.get("call_id", "ERR")
            pending_calls[call_id] = {"metadata": {
                "customer_id": cust.get("id"),
                "customer_name": cust.get("name"),
                "phone": phone,
                "address": cust.get("address", ""),
                "neighborhood": cust.get("neighborhood", ""),
                "product_id": product_id,
                "product_name": product_name,
                "quantity": str(quantity),
                "unit_price": str(unit_price),
                "payment_method": "pix"
            }}
            results.append({"name": cust.get("name"), "phone": phone, "call_id": call_id, "action": "CALLED"})
        except Exception as e:
            results.append({"name": cust.get("name"), "phone": phone, "error": str(e), "action": "ERROR"})

    return jsonify({"count": len(results), "results": results})

@app.route('/daily-report', methods=['GET'])
def daily_report():
    """Relatório diário de todas as etapas do pipeline."""
    token = supabase_login()
    from datetime import date
    today = date.today().isoformat()

    sales = supabase_rpc("ai_sales_summary_for_date", {"p_date": today}, token)
    inactive = get_inactive_customers(token, DAYS_INACTIVE)

    report = (
        f"📊 *Gas Pipeline — Relatório do Dia*\n\n"
        f"*Data:* {today}\n"
        f"*Vendas hoje:* {sales[0].get('sales_count', 0) if sales else 0}\n"
        f"*Receita:* R$ {sales[0].get('revenue', 0):.2f}" if sales else ""
        f"\n*Clientes inativos 35d+:* {len(inactive)}"
        f"\n*Chamadas pendentes:* {len(pending_calls)}"
        f"\n*Aprovações pendentes:* {len(pending_approvals)}"
    )
    slack_send(report)
    return jsonify({"report": report})

# ─── MAIN ─────────────────────────────────────────────────────────────────

if __name__ == '__main__':
    print(f"\n🚀 Gas Outbound Pipeline | Port {PORT}")
    print(f"[CONFIG] Inactive days: {DAYS_INACTIVE}")
    print(f"[CONFIG] Retell number: {RETELL_NUMBER}")
    app.run(host='0.0.0.0', port=PORT, debug=False)