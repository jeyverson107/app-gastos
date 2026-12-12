"""
App de Gastos do Casal - Versão 1
Streamlit + Supabase (projeto sistema-pmpe, tabelas fin_*)
"""
import calendar
from datetime import date

import pandas as pd
import streamlit as st
from supabase import create_client

st.set_page_config(page_title="Nossos Gastos", page_icon="💰", layout="centered")

MESES = ["Janeiro", "Fevereiro", "Março", "Abril", "Maio", "Junho", "Julho",
         "Agosto", "Setembro", "Outubro", "Novembro", "Dezembro"]
GRUPOS = {"essencial": "Essenciais (meta 50%)", "desejo": "Desejos (meta 30%)",
          "dividas_poupanca": "Dívidas e poupança (meta 20%)"}
FORMAS = ["Pix", "Débito", "Dinheiro", "Boleto", "Cartão de crédito (já na fatura)"]


# ----------------------------------------------------------------- utilidades
def brl(v):
    v = float(v or 0)
    return "R$ " + f"{v:,.2f}".replace(",", "X").replace(".", ",").replace("X", ".")


def limites_mes(ano, mes):
    ini = date(ano, mes, 1)
    fim = date(ano + 1, 1, 1) if mes == 12 else date(ano, mes + 1, 1)
    return ini.isoformat(), fim.isoformat()


def sb():
    return st.session_state["sb"]


def uid():
    return st.session_state["user_id"]


# ------------------------------------------------------------------ login
def tela_login():
    st.title("💰 Nossos Gastos")
    st.caption("Entre com o seu login individual.")
    with st.form("login"):
        email = st.text_input("E-mail")
        senha = st.text_input("Senha", type="password")
        ok = st.form_submit_button("Entrar", width="stretch")
    if ok:
        try:
            cliente = create_client(st.secrets["SUPABASE_URL"], st.secrets["SUPABASE_KEY"])
            resp = cliente.auth.sign_in_with_password({"email": email.strip(), "password": senha})
            st.session_state["sb"] = cliente
            st.session_state["user_id"] = resp.user.id
            st.rerun()
        except Exception:
            st.error("E-mail ou senha incorretos.")


def garantir_perfil():
    perfis = sb().table("fin_perfis").select("*").execute().data
    meu = [p for p in perfis if p["user_id"] == uid()]
    if not meu:
        st.subheader("Primeiro acesso")
        nome = st.text_input("Como você quer aparecer no app? (ex.: seu primeiro nome)")
        if st.button("Salvar nome") and nome.strip():
            sb().table("fin_perfis").insert({"user_id": uid(), "nome": nome.strip()}).execute()
            st.rerun()
        st.stop()
    return {p["user_id"]: p["nome"] for p in perfis}


# ------------------------------------------------------------ carregamentos
def carregar_categorias(somente_ativas=True):
    q = sb().table("fin_categorias").select("*").order("nome")
    if somente_ativas:
        q = q.eq("ativa", True)
    return q.execute().data


def carregar_lancamentos(ano, mes):
    ini, fim = limites_mes(ano, mes)
    dados = (sb().table("fin_lancamentos").select("*")
             .gte("data", ini).lt("data", fim).order("data", desc=True).execute().data)
    df = pd.DataFrame(dados)
    if df.empty:
        df = pd.DataFrame(columns=["id", "user_id", "tipo", "escopo", "categoria_id",
                                   "descricao", "valor", "data", "forma_pagamento", "fixa_id"])
    df["valor"] = pd.to_numeric(df["valor"]).astype(float)
    return df


def ler_config():
    return {c["chave"]: c["valor"] for c in sb().table("fin_config").select("*").execute().data}


def salvar_config(chave, valor):
    sb().table("fin_config").upsert({"chave": chave, "valor": str(valor)}).execute()


# ------------------------------------------------------------------ telas
def tela_lancar(nomes):
    st.header("➕ Novo lançamento")
    st.caption(f"Será registrado no nome de **{nomes[uid()]}**.")
    tipo = st.radio("Tipo", ["Despesa", "Receita"], horizontal=True)
    t = "despesa" if tipo == "Despesa" else "receita"
    cats = [c for c in carregar_categorias() if c["tipo"] == t]
    if not cats:
        st.warning("Cadastre uma categoria em Configurações primeiro.")
        return
    with st.form("novo", clear_on_submit=True):
        valor = st.number_input("Valor (R$)", min_value=0.0, step=10.0, format="%.2f")
        cat = st.selectbox("Categoria", cats, format_func=lambda c: c["nome"])
        descricao = st.text_input("Descrição (opcional)")
        data_l = st.date_input("Data", value=date.today(), format="DD/MM/YYYY")
        escopo, forma = "pessoal", None
        if t == "despesa":
            escopo = st.radio("De quem é essa despesa?", ["Minha (pessoal)", "Da casa"],
                              horizontal=True)
            escopo = "casa" if escopo == "Da casa" else "pessoal"
            forma = st.selectbox("Forma de pagamento", FORMAS)
        ok = st.form_submit_button("Salvar", width="stretch")
    if ok:
        if valor <= 0:
            st.error("Informe um valor maior que zero.")
            return
        sb().table("fin_lancamentos").insert({
            "user_id": uid(), "tipo": t, "escopo": escopo, "categoria_id": cat["id"],
            "descricao": descricao or None, "valor": valor, "data": data_l.isoformat(),
            "forma_pagamento": forma,
        }).execute()
        st.success(f"{tipo} de {brl(valor)} salva.")
    st.info("💳 Fatura do cartão: lance uma vez por mês, como despesa da categoria "
            "'Fatura do cartão de crédito', no dia em que pagar.")


def tela_painel(nomes, ano, mes):
    st.header(f"📊 Painel · {MESES[mes - 1]}/{ano}")
    df = carregar_lancamentos(ano, mes)
    cats = {c["id"]: c for c in carregar_categorias(False)}
    cfg = ler_config()
    amarelo, vermelho = float(cfg.get("alerta_amarelo", 70)), float(cfg.get("alerta_vermelho", 90))

    receitas = df[df.tipo == "receita"]
    despesas = df[df.tipo == "despesa"]
    tot_rec, tot_desp = receitas.valor.sum(), despesas.valor.sum()

    c1, c2, c3 = st.columns(3)
    c1.metric("Receitas", brl(tot_rec))
    c2.metric("Despesas", brl(tot_desp))
    c3.metric("Saldo", brl(tot_rec - tot_desp))

    # ---- quem está gastando mais, proporcionalmente à renda
    st.subheader("Renda comprometida de cada um")
    pessoas = list(nomes.items())
    cols = st.columns(len(pessoas))
    rendas = {}
    for col, (pid, nome) in zip(cols, pessoas):
        rec = receitas[receitas.user_id == pid].valor.sum()
        desp = despesas[despesas.user_id == pid].valor.sum()
        rendas[pid] = rec
        with col:
            if rec > 0:
                pct = desp / rec * 100
                sinal = "🟢" if pct < amarelo else ("🟡" if pct < vermelho else "🔴")
                st.metric(nome, f"{sinal} {pct:.0f}%")
                st.progress(min(pct / 100, 1.0))
            else:
                st.metric(nome, "sem receita")
            st.caption(f"Gastou {brl(desp)} de {brl(rec)}")

    # ---- contas da casa: quem pagou x parte justa
    casa = despesas[despesas.escopo == "casa"]
    renda_total = sum(rendas.values())
    if not casa.empty:
        st.subheader("🏠 Contas da casa")
        tot_casa = casa.valor.sum()
        st.caption(f"Total da casa no mês: {brl(tot_casa)} · divisão proporcional à renda")
        for pid, nome in pessoas:
            pagou = casa[casa.user_id == pid].valor.sum()
            if renda_total > 0:
                parte = rendas[pid] / renda_total
                justo = tot_casa * parte
                dif = pagou - justo
                txt = (f"pagou {brl(dif)} a mais" if dif > 0.009 else
                       f"falta {brl(-dif)}" if dif < -0.009 else "em dia")
                st.write(f"**{nome}** pagou {brl(pagou)} · parte justa {brl(justo)} "
                         f"({parte * 100:.0f}%) → {txt}")
            else:
                st.write(f"**{nome}** pagou {brl(pagou)}")
        if renda_total == 0:
            st.caption("Lancem as receitas do mês para calcular a parte justa.")

    if despesas.empty:
        return

    # ---- fixas x variáveis e regra 50-30-20
    despesas = despesas.assign(
        natureza=despesas.categoria_id.map(lambda i: (cats.get(i) or {}).get("natureza") or "variavel"),
        grupo=despesas.categoria_id.map(lambda i: (cats.get(i) or {}).get("grupo") or "essencial"),
        categoria=despesas.categoria_id.map(lambda i: (cats.get(i) or {}).get("nome", "Sem categoria")),
    )
    st.subheader("Fixas × variáveis")
    f1, f2 = st.columns(2)
    f1.metric("Fixas", brl(despesas[despesas.natureza == "fixa"].valor.sum()))
    f2.metric("Variáveis", brl(despesas[despesas.natureza == "variavel"].valor.sum()))

    if tot_rec > 0:
        st.subheader("Termômetro 50-30-20 (do casal)")
        metas = {"essencial": 50, "desejo": 30, "dividas_poupanca": 20}
        for g, rotulo in GRUPOS.items():
            pct = despesas[despesas.grupo == g].valor.sum() / tot_rec * 100
            alerta = " ⚠️ acima da meta" if (g != "dividas_poupanca" and pct > metas[g]) else ""
            st.write(f"{rotulo}: **{pct:.0f}%** da renda{alerta}")
            st.progress(min(pct / 100, 1.0))

    st.subheader("Gastos por categoria")
    por_cat = despesas.groupby("categoria").valor.sum().sort_values(ascending=False)
    st.bar_chart(por_cat, horizontal=True)

    estouradas = []
    for cid, c in cats.items():
        if c.get("limite_mensal"):
            gasto = despesas[despesas.categoria_id == cid].valor.sum()
            if gasto > float(c["limite_mensal"]):
                estouradas.append(f"{c['nome']}: {brl(gasto)} de {brl(c['limite_mensal'])}")
    if estouradas:
        st.warning("Limites estourados:\n\n- " + "\n- ".join(estouradas))


def tela_fixas(nomes, ano, mes):
    st.header(f"📌 Despesas fixas · {MESES[mes - 1]}/{ano}")
    fixas = sb().table("fin_fixas").select("*").eq("ativa", True).order("dia_vencimento").execute().data
    if not fixas:
        st.info("Nenhuma despesa fixa cadastrada. Cadastre em Configurações.")
        return
    df = carregar_lancamentos(ano, mes)
    pagas = df[df.fixa_id.notna()]
    total_prev = sum(float(f["valor_previsto"]) for f in fixas)
    st.caption(f"Previsto no mês: {brl(total_prev)}")
    for f in fixas:
        reg = pagas[pagas.fixa_id == f["id"]]
        venc = f" · vence dia {f['dia_vencimento']}" if f.get("dia_vencimento") else ""
        with st.container(border=True):
            st.markdown(f"**{f['descricao']}** — previsto {brl(f['valor_previsto'])}{venc}")
            if not reg.empty:
                r = reg.iloc[0]
                st.success(f"✅ Paga: {brl(r.valor)} por {nomes.get(r.user_id, '?')}")
            else:
                c1, c2 = st.columns([2, 1])
                v = c1.number_input("Valor pago", value=float(f["valor_previsto"]), step=10.0,
                                    format="%.2f", key=f"v{f['id']}", label_visibility="collapsed")
                if c2.button("Marcar paga", key=f"b{f['id']}", width="stretch"):
                    hoje = date.today()
                    dia = hoje if (hoje.year, hoje.month) == (ano, mes) else date(ano, mes, 1)
                    sb().table("fin_lancamentos").insert({
                        "user_id": uid(), "tipo": "despesa", "escopo": f["escopo"],
                        "categoria_id": f["categoria_id"], "descricao": f["descricao"],
                        "valor": v, "data": dia.isoformat(), "fixa_id": f["id"],
                    }).execute()
                    st.rerun()


def plano_dividas(dividas, valor_mensal, criterio):
    abertas = [d for d in dividas if d["situacao"] != "quitada"]
    if criterio == "Menor valor primeiro (bola de neve)":
        abertas.sort(key=lambda d: float(d["valor_desconto"]))
    else:
        abertas.sort(key=lambda d: -(1 - float(d["valor_desconto"]) / float(d["valor_original"] or 1)))
    plano, acumulado, mes_n = [], 0.0, 0
    hoje = date.today()
    for d in abertas:
        alvo = float(d["valor_desconto"])
        while acumulado < alvo and valor_mensal > 0 and mes_n < 240:
            mes_n += 1
            acumulado += valor_mensal
        if acumulado >= alvo:
            acumulado -= alvo
            m = (hoje.month - 1 + max(mes_n - 1, 0))
            prev = f"{MESES[m % 12][:3]}/{hoje.year + m // 12}"
        else:
            prev = "defina o valor mensal"
        plano.append((d, prev))
    return plano


def tela_dividas(nomes):
    st.header("🎯 Dívidas (Serasa)")
    dividas = sb().table("fin_dividas").select("*").order("valor_desconto").execute().data
    cfg = ler_config()

    with st.expander("➕ Cadastrar dívida"):
        with st.form("nova_div", clear_on_submit=True):
            credor = st.text_input("Credor (empresa)")
            dono = st.selectbox("De quem é a dívida?", list(nomes.items()), format_func=lambda x: x[1])
            vo = st.number_input("Valor original (R$)", min_value=0.0, step=50.0, format="%.2f")
            vd = st.number_input("Valor com desconto do Serasa (R$)", min_value=0.0, step=50.0, format="%.2f")
            lim = st.date_input("Oferta válida até (opcional)", value=None, format="DD/MM/YYYY")
            obs = st.text_input("Observação (opcional)")
            if st.form_submit_button("Salvar dívida", width="stretch"):
                if not credor or vd <= 0:
                    st.error("Informe o credor e o valor com desconto.")
                else:
                    sb().table("fin_dividas").insert({
                        "credor": credor, "user_id": dono[0], "valor_original": vo or vd,
                        "valor_desconto": vd, "data_limite_oferta": lim.isoformat() if lim else None,
                        "observacao": obs or None}).execute()
                    st.rerun()

    if not dividas:
        st.info("Nenhuma dívida cadastrada ainda.")
        return

    abertas = [d for d in dividas if d["situacao"] != "quitada"]
    quitadas = [d for d in dividas if d["situacao"] == "quitada"]
    c1, c2, c3 = st.columns(3)
    c1.metric("Em aberto (c/ desconto)", brl(sum(float(d["valor_desconto"]) for d in abertas)))
    c2.metric("Economia c/ descontos", brl(sum(float(d["valor_original"]) - float(d["valor_desconto"]) for d in abertas)))
    c3.metric("Quitadas", f"{len(quitadas)} de {len(dividas)}")
    st.progress(len(quitadas) / len(dividas))

    st.subheader("Plano de pagamento")
    valor_mensal = st.number_input("Quanto vocês conseguem separar por mês para as dívidas? (R$)",
                                   min_value=0.0, step=50.0, format="%.2f",
                                   value=float(cfg.get("valor_mensal_dividas", 0) or 0))
    if valor_mensal != float(cfg.get("valor_mensal_dividas", 0) or 0):
        salvar_config("valor_mensal_dividas", valor_mensal)
    criterio = st.radio("Ordem de pagamento", ["Menor valor primeiro (bola de neve)",
                                                "Maior desconto primeiro"])
    for i, (d, prev) in enumerate(plano_dividas(dividas, valor_mensal, criterio), 1):
        desc = 1 - float(d["valor_desconto"]) / float(d["valor_original"] or 1)
        with st.container(border=True):
            st.markdown(f"**{i}. {d['credor']}** · {nomes.get(d['user_id'], '-')}")
            st.write(f"{brl(d['valor_desconto'])} (era {brl(d['valor_original'])}, "
                     f"desconto de {desc * 100:.0f}%) · previsão: **{prev}**")
            if d.get("data_limite_oferta"):
                lim = date.fromisoformat(d["data_limite_oferta"])
                st.caption(f"Oferta válida até {lim:%d/%m/%Y}" +
                           (" — ⚠️ vencida, confira no Serasa" if lim < date.today() else ""))
            b1, b2 = st.columns(2)
            if b1.button("✅ Quitei", key=f"q{d['id']}", width="stretch"):
                sb().table("fin_dividas").update({"situacao": "quitada",
                                                  "data_quitacao": date.today().isoformat()}).eq("id", d["id"]).execute()
                st.rerun()
            if b2.button("🗑️ Excluir", key=f"x{d['id']}", width="stretch"):
                sb().table("fin_dividas").delete().eq("id", d["id"]).execute()
                st.rerun()
    if quitadas:
        with st.expander(f"Dívidas quitadas ({len(quitadas)})"):
            for d in quitadas:
                st.write(f"✅ {d['credor']} — {brl(d['valor_desconto'])} em {d.get('data_quitacao') or '-'}")
    st.caption("Dica: ao pagar uma dívida, lance também uma despesa na categoria "
               "'Pagamento de dívidas' para ela entrar no painel.")


def tela_historico(nomes, ano, mes):
    st.header(f"📜 Histórico · {MESES[mes - 1]}/{ano}")
    df = carregar_lancamentos(ano, mes)
    if df.empty:
        st.info("Nenhum lançamento neste mês.")
        return
    cats = {c["id"]: c["nome"] for c in carregar_categorias(False)}
    filtro = st.selectbox("Mostrar", ["Todos"] + list(nomes.values()))
    tab = df.assign(
        Data=pd.to_datetime(df.data).dt.strftime("%d/%m"),
        Quem=df.user_id.map(nomes),
        Tipo=df.tipo.str.capitalize(),
        Categoria=df.categoria_id.map(cats),
        Escopo=df.escopo.map({"pessoal": "Pessoal", "casa": "Casa"}),
        Valor=df.valor.map(brl),
        Descrição=df.descricao.fillna(""),
    )
    if filtro != "Todos":
        tab = tab[tab.Quem == filtro]
    st.dataframe(tab[["Data", "Quem", "Tipo", "Categoria", "Escopo", "Valor", "Descrição"]],
                 hide_index=True, width="stretch")
    st.download_button("⬇️ Baixar planilha (CSV)", tab.to_csv(index=False, sep=";").encode("utf-8-sig"),
                       file_name=f"gastos_{ano}_{mes:02d}.csv", mime="text/csv")

    st.subheader("Excluir um lançamento meu")
    meus = df[df.user_id == uid()]
    if meus.empty:
        st.caption("Você não tem lançamentos neste mês.")
        return
    escolha = st.selectbox("Escolha", meus.to_dict("records"), format_func=lambda r:
                           f"{pd.to_datetime(r['data']):%d/%m} · {cats.get(r['categoria_id'], '')} · {brl(r['valor'])}")
    if st.button("🗑️ Excluir lançamento"):
        sb().table("fin_lancamentos").delete().eq("id", escolha["id"]).execute()
        st.success("Lançamento excluído.")
        st.rerun()


def tela_config():
    st.header("⚙️ Configurações")
    cats_all = carregar_categorias(False)
    cats_desp = [c for c in cats_all if c["tipo"] == "despesa" and c["ativa"]]

    st.subheader("Despesas fixas")
    with st.expander("➕ Nova despesa fixa"):
        with st.form("nova_fixa", clear_on_submit=True):
            d = st.text_input("Descrição (ex.: Aluguel)")
            c = st.selectbox("Categoria", cats_desp, format_func=lambda x: x["nome"])
            v = st.number_input("Valor previsto (R$)", min_value=0.0, step=10.0, format="%.2f")
            dia = st.number_input("Dia de vencimento", min_value=1, max_value=31, value=10)
            esc = st.radio("É de quem?", ["Da casa", "Pessoal"], horizontal=True)
            if st.form_submit_button("Salvar", width="stretch") and d:
                sb().table("fin_fixas").insert({
                    "descricao": d, "categoria_id": c["id"], "valor_previsto": v,
                    "dia_vencimento": int(dia), "escopo": "casa" if esc == "Da casa" else "pessoal"}).execute()
                st.rerun()
    for f in sb().table("fin_fixas").select("*").eq("ativa", True).order("descricao").execute().data:
        a, b = st.columns([3, 1])
        a.write(f"{f['descricao']} — {brl(f['valor_previsto'])}")
        if b.button("Remover", key=f"rf{f['id']}"):
            sb().table("fin_fixas").update({"ativa": False}).eq("id", f["id"]).execute()
            st.rerun()

    st.subheader("Categorias")
    with st.expander("➕ Nova categoria"):
        with st.form("nova_cat", clear_on_submit=True):
            nome = st.text_input("Nome")
            tipo = st.radio("Tipo", ["despesa", "receita"], horizontal=True)
            nat = st.radio("Natureza (só despesa)", ["variavel", "fixa"], horizontal=True)
            grupo = st.selectbox("Grupo 50-30-20 (só despesa)", list(GRUPOS), format_func=GRUPOS.get)
            lim = st.number_input("Limite mensal (0 = sem limite)", min_value=0.0, step=50.0)
            if st.form_submit_button("Salvar", width="stretch") and nome:
                sb().table("fin_categorias").insert({
                    "nome": nome, "tipo": tipo,
                    "natureza": nat if tipo == "despesa" else None,
                    "grupo": grupo if tipo == "despesa" else None,
                    "limite_mensal": lim or None}).execute()
                st.rerun()
    for c in [c for c in cats_all if c["ativa"]]:
        a, b, d = st.columns([3, 1.3, 1])
        a.write(f"{c['nome']} ({c['tipo']})")
        novo = b.number_input("Limite", value=float(c["limite_mensal"] or 0), step=50.0,
                              key=f"l{c['id']}", label_visibility="collapsed")
        if novo != float(c["limite_mensal"] or 0):
            sb().table("fin_categorias").update({"limite_mensal": novo or None}).eq("id", c["id"]).execute()
        if d.button("Remover", key=f"rc{c['id']}"):
            sb().table("fin_categorias").update({"ativa": False}).eq("id", c["id"]).execute()
            st.rerun()
    st.caption("A coluna do meio é o limite mensal da categoria (0 = sem limite). "
               "Remover só esconde a categoria; os lançamentos antigos continuam.")

    st.subheader("Alertas do painel")
    cfg = ler_config()
    a1 = st.slider("Amarelo a partir de (% da renda)", 30, 100, int(float(cfg.get("alerta_amarelo", 70))))
    a2 = st.slider("Vermelho a partir de (% da renda)", 30, 120, int(float(cfg.get("alerta_vermelho", 90))))
    if st.button("Salvar alertas"):
        salvar_config("alerta_amarelo", a1)
        salvar_config("alerta_vermelho", a2)
        st.success("Alertas salvos.")


# ------------------------------------------------------------------ principal
if "sb" not in st.session_state:
    tela_login()
    st.stop()

nomes = garantir_perfil()

with st.sidebar:
    st.markdown(f"Olá, **{nomes[uid()]}**")
    pagina = st.radio("Menu", ["➕ Lançar", "📊 Painel", "📌 Fixas", "🎯 Dívidas",
                               "📜 Histórico", "⚙️ Configurações"])
    hoje = date.today()
    mes = st.selectbox("Mês", range(1, 13), index=hoje.month - 1, format_func=lambda m: MESES[m - 1])
    ano = st.number_input("Ano", min_value=2024, max_value=2100, value=hoje.year, step=1)
    if st.button("Sair"):
        try:
            sb().auth.sign_out()
        finally:
            st.session_state.clear()
            st.rerun()

if pagina == "➕ Lançar":
    tela_lancar(nomes)
elif pagina == "📊 Painel":
    tela_painel(nomes, int(ano), mes)
elif pagina == "📌 Fixas":
    tela_fixas(nomes, int(ano), mes)
elif pagina == "🎯 Dívidas":
    tela_dividas(nomes)
elif pagina == "📜 Histórico":
    tela_historico(nomes, int(ano), mes)
else:
    tela_config()
