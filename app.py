"""
Backend simples em Python (usando apenas bibliotecas nativas, sem precisar instalar nada).
Funciona tanto localmente (ThreadingHTTPServer) quanto na nuvem via WSGI (PythonAnywhere):
1. Entrega os arquivos do Frontend (index.html e style.css) para o navegador.
2. Disponibiliza uma API REST (/api/cadastro, /api/login, /api/logout, /api/sessao e /api/tarefas)
   com contas individuais protegidas por senha/PIN, salvando os dados em SQLite (tarefas.db).
"""

from contextlib import contextmanager
import hashlib
import hmac
from http import HTTPStatus
from http.cookies import SimpleCookie
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
import re
import secrets
import sqlite3
import sys
from urllib.parse import parse_qs

# Pasta onde este arquivo está salvo (para encontrar o HTML, o CSS e o banco SQLite)
PASTA_ATUAL = os.path.dirname(os.path.abspath(__file__))
ARQUIVO_BANCO = os.path.join(PASTA_ATUAL, "tarefas.db")
TAMANHO_MAXIMO_CORPO = 1024 * 1024  # 1 MB
TAMANHO_MAXIMO_TEXTO = 300
TAMANHO_MINIMO_SENHA = 4
TAMANHO_MAXIMO_SENHA = 100
REGEX_USUARIO = re.compile(r"^[a-z0-9_-]{2,30}$")


def obter_porta():
    """Obtém a porta da variável de ambiente PORT ou usa 8000 como padrão."""
    valor = os.environ.get("PORT", "8000")
    try:
        porta = int(valor)
        if 1 <= porta <= 65535:
            return porta
    except ValueError:
        pass
    print(f"Aviso: PORT='{valor}' inválida; usando porta 8000.", file=sys.stderr)
    return 8000


def obter_host():
    """Obtém o host da variável de ambiente HOST (padrão 127.0.0.1; use 0.0.0.0 na rede local)."""
    return os.environ.get("HOST", "127.0.0.1").strip() or "127.0.0.1"


HOST = obter_host()
PORTA = obter_porta()


@contextmanager
def conectar_banco():
    """Abre conexão com o banco SQLite, gerencia transação e fecha ao sair."""
    conn = sqlite3.connect(ARQUIVO_BANCO, timeout=10)
    conn.row_factory = sqlite3.Row
    conn.execute("PRAGMA foreign_keys = ON")
    try:
        yield conn
        conn.commit()
    except Exception:
        conn.rollback()
        raise
    finally:
        conn.close()


def inicializar_banco():
    """Cria as tabelas de usuários, sessões e tarefas caso ainda não existam."""
    with conectar_banco() as conn:
        conn.executescript(
            """
            CREATE TABLE IF NOT EXISTS usuarios (
                nome TEXT PRIMARY KEY,
                senha_hash TEXT NOT NULL,
                criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP
            );

            CREATE TABLE IF NOT EXISTS sessoes (
                token TEXT PRIMARY KEY,
                usuario TEXT NOT NULL,
                criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (usuario) REFERENCES usuarios(nome) ON DELETE CASCADE
            );

            CREATE TABLE IF NOT EXISTS tarefas (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                usuario TEXT NOT NULL,
                texto TEXT NOT NULL,
                concluida INTEGER NOT NULL DEFAULT 0,
                criado_em TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP,
                FOREIGN KEY (usuario) REFERENCES usuarios(nome) ON DELETE CASCADE
            );
            """
        )


def gerar_hash_senha(senha):
    """Gera um hash seguro com salt aleatório usando PBKDF2-HMAC-SHA256."""
    salt = secrets.token_hex(16)
    derivado = hashlib.pbkdf2_hmac(
        "sha256", senha.encode("utf-8"), salt.encode("utf-8"), 100_000
    ).hex()
    return f"{salt}${derivado}"


def verificar_senha(senha, senha_hash):
    """Verifica se a senha informada corresponde ao hash salvo."""
    if not isinstance(senha_hash, str) or "$" not in senha_hash:
        return False
    salt, hash_salvo = senha_hash.split("$", 1)
    derivado = hashlib.pbkdf2_hmac(
        "sha256", senha.encode("utf-8"), salt.encode("utf-8"), 100_000
    ).hex()
    return hmac.compare_digest(derivado, hash_salvo)


def linha_para_tarefa(linha):
    return {
        "id": int(linha["id"]),
        "texto": str(linha["texto"]),
        "concluida": bool(linha["concluida"]),
    }


def resposta_arquivo(nome_arquivo, tipo_conteudo):
    caminho = os.path.join(PASTA_ATUAL, nome_arquivo)
    try:
        with open(caminho, "rb") as arquivo:
            conteudo = arquivo.read()
        cabecalhos = [
            ("Content-Type", tipo_conteudo),
            ("Content-Length", str(len(conteudo))),
            ("Cache-Control", "no-store"),
        ]
        return 200, cabecalhos, conteudo
    except FileNotFoundError:
        return resposta_json(404, {"erro": f"Arquivo não encontrado: {nome_arquivo}"})


def resposta_json(status, dados, cabecalhos_extras=None):
    corpo = json.dumps(dados, ensure_ascii=False).encode("utf-8")
    cabecalhos = [
        ("Content-Type", "application/json; charset=utf-8"),
        ("Content-Length", str(len(corpo))),
    ]
    if cabecalhos_extras:
        cabecalhos.extend(cabecalhos_extras)
    return status, cabecalhos, corpo


def obter_token_sessao(cabecalho_cookie):
    if not cabecalho_cookie:
        return None
    cookie = SimpleCookie()
    try:
        cookie.load(cabecalho_cookie)
    except Exception:
        return None
    morsel = cookie.get("sessao")
    return morsel.value if morsel else None


def obter_usuario_autenticado(cabecalho_cookie):
    token = obter_token_sessao(cabecalho_cookie)
    if not token:
        return None
    try:
        with conectar_banco() as conn:
            linha = conn.execute(
                "SELECT usuario FROM sessoes WHERE token = ?", (token,)
            ).fetchone()
        return linha["usuario"] if linha else None
    except sqlite3.Error:
        return None


def ler_json(tamanho_str, ler_bytes):
    """Lê e converte o corpo da requisição de JSON para dicionário Python."""
    try:
        tamanho = int(tamanho_str or "0")
    except ValueError:
        return None, resposta_json(400, {"erro": "Content-Length inválido"})

    if tamanho < 0 or tamanho > TAMANHO_MAXIMO_CORPO:
        return None, resposta_json(413, {"erro": "Tamanho da requisição inválido ou muito grande"})

    try:
        corpo = ler_bytes(tamanho).decode("utf-8")
    except UnicodeDecodeError:
        return None, resposta_json(400, {"erro": "Codificação UTF-8 inválida"})

    try:
        dados = json.loads(corpo)
    except json.JSONDecodeError:
        return None, resposta_json(400, {"erro": "JSON inválido"})

    if not isinstance(dados, dict):
        return None, resposta_json(400, {"erro": "JSON deve ser um objeto"})

    return dados, None


def obter_id_query(query_string):
    """Extrai e valida o parâmetro ?id=... da URL."""
    parametros = parse_qs(query_string)
    try:
        return int(parametros.get("id", [""])[0]), None
    except ValueError:
        return None, resposta_json(400, {"erro": "ID inválido"})


def validar_texto(valor, mensagem_vazio):
    """Valida se o texto é string não vazia dentro do limite permitido."""
    if not isinstance(valor, str):
        return None, resposta_json(400, {"erro": "O campo 'texto' deve ser uma string"})
    texto = valor.strip()
    if not texto:
        return None, resposta_json(400, {"erro": mensagem_vazio})
    if len(texto) > TAMANHO_MAXIMO_TEXTO:
        return None, resposta_json(
            400,
            {"erro": f"O texto da tarefa deve ter no máximo {TAMANHO_MAXIMO_TEXTO} caracteres"},
        )
    return texto, None


def validar_credenciais(dados):
    usuario_bruto = dados.get("usuario", "")
    senha = dados.get("senha", "")

    if not isinstance(usuario_bruto, str) or not isinstance(senha, str):
        return None, None, resposta_json(400, {"erro": "Usuário e senha devem ser texto"})

    usuario = usuario_bruto.strip().lower()
    if not REGEX_USUARIO.match(usuario):
        return (
            None,
            None,
            resposta_json(
                400,
                {"erro": "Usuário deve ter 2 a 30 caracteres (letras sem acento, números, _ ou -)"},
            ),
        )

    if len(senha) < TAMANHO_MINIMO_SENHA or len(senha) > TAMANHO_MAXIMO_SENHA:
        return (
            None,
            None,
            resposta_json(
                400,
                {"erro": f"A senha/PIN deve ter entre {TAMANHO_MINIMO_SENHA} e {TAMANHO_MAXIMO_SENHA} caracteres"},
            ),
        )

    return usuario, senha, None


def processar_requisicao(metodo, rota, query_string, cabecalho_cookie, content_length, ler_bytes):
    """Processa qualquer requisição HTTP (compartilhado entre HTTPServer e WSGI)."""
    if metodo == "GET":
        if rota == "/":
            return resposta_arquivo("index.html", "text/html; charset=utf-8")
        if rota == "/style.css":
            return resposta_arquivo("style.css", "text/css; charset=utf-8")
        if rota == "/api/sessao":
            usuario = obter_usuario_autenticado(cabecalho_cookie)
            if usuario:
                return resposta_json(200, {"autenticado": True, "usuario": usuario})
            return resposta_json(200, {"autenticado": False})
        if rota == "/api/tarefas":
            usuario = obter_usuario_autenticado(cabecalho_cookie)
            if not usuario:
                return resposta_json(401, {"erro": "Faça login para continuar"})
            try:
                with conectar_banco() as conn:
                    linhas = conn.execute(
                        "SELECT id, texto, concluida FROM tarefas WHERE usuario = ? ORDER BY id ASC",
                        (usuario,),
                    ).fetchall()
                return resposta_json(200, [linha_para_tarefa(l) for l in linhas])
            except sqlite3.Error:
                return resposta_json(500, {"erro": "Erro ao consultar banco de dados"})
        return resposta_json(404, {"erro": "Rota não encontrada"})

    if metodo == "POST":
        if rota == "/api/logout":
            token = obter_token_sessao(cabecalho_cookie)
            if token:
                try:
                    with conectar_banco() as conn:
                        conn.execute("DELETE FROM sessoes WHERE token = ?", (token,))
                except sqlite3.Error:
                    pass
            return resposta_json(
                200,
                {"ok": True},
                [("Set-Cookie", "sessao=; Path=/; Max-Age=0; HttpOnly; SameSite=Lax")],
            )

        dados, erro = ler_json(content_length, ler_bytes)
        if erro:
            return erro

        if rota == "/api/cadastro":
            usuario, senha, erro = validar_credenciais(dados)
            if erro:
                return erro

            token = secrets.token_urlsafe(32)
            senha_hash = gerar_hash_senha(senha)
            try:
                with conectar_banco() as conn:
                    conn.execute(
                        "INSERT INTO usuarios (nome, senha_hash) VALUES (?, ?)",
                        (usuario, senha_hash),
                    )
                    conn.execute(
                        "INSERT INTO sessoes (token, usuario) VALUES (?, ?)",
                        (token, usuario),
                    )
            except sqlite3.IntegrityError:
                return resposta_json(409, {"erro": "Esse nome de usuário já existe"})
            except sqlite3.Error:
                return resposta_json(500, {"erro": "Erro ao salvar conta no banco de dados"})

            return resposta_json(
                201,
                {"autenticado": True, "usuario": usuario},
                [("Set-Cookie", f"sessao={token}; Path=/; HttpOnly; SameSite=Lax")],
            )

        if rota == "/api/login":
            usuario, senha, erro = validar_credenciais(dados)
            if erro:
                return erro

            token = secrets.token_urlsafe(32)
            try:
                with conectar_banco() as conn:
                    linha = conn.execute(
                        "SELECT senha_hash FROM usuarios WHERE nome = ?", (usuario,)
                    ).fetchone()
                    if not linha or not verificar_senha(senha, linha["senha_hash"]):
                        return resposta_json(401, {"erro": "Usuário ou senha inválidos"})
                    conn.execute(
                        "INSERT INTO sessoes (token, usuario) VALUES (?, ?)",
                        (token, usuario),
                    )
            except sqlite3.Error:
                return resposta_json(500, {"erro": "Erro ao autenticar no banco de dados"})

            return resposta_json(
                200,
                {"autenticado": True, "usuario": usuario},
                [("Set-Cookie", f"sessao={token}; Path=/; HttpOnly; SameSite=Lax")],
            )

        if rota != "/api/tarefas":
            return resposta_json(404, {"erro": "Rota não encontrada"})

        usuario = obter_usuario_autenticado(cabecalho_cookie)
        if not usuario:
            return resposta_json(401, {"erro": "Faça login para continuar"})

        texto, erro = validar_texto(
            dados.get("texto", ""), "Digite uma tarefa antes de enviar"
        )
        if erro:
            return erro

        try:
            with conectar_banco() as conn:
                cursor = conn.execute(
                    "INSERT INTO tarefas (usuario, texto, concluida) VALUES (?, ?, 0)",
                    (usuario, texto),
                )
                nova_tarefa = {"id": cursor.lastrowid, "texto": texto, "concluida": False}
        except sqlite3.Error:
            return resposta_json(500, {"erro": "Erro ao salvar tarefa no banco de dados"})

        return resposta_json(201, nova_tarefa)

    if metodo == "PATCH":
        if rota != "/api/tarefas":
            return resposta_json(404, {"erro": "Rota não encontrada"})

        usuario = obter_usuario_autenticado(cabecalho_cookie)
        if not usuario:
            return resposta_json(401, {"erro": "Faça login para continuar"})

        id_alvo, erro = obter_id_query(query_string)
        if erro:
            return erro

        dados, erro = ler_json(content_length, ler_bytes)
        if erro:
            return erro

        if "texto" not in dados and "concluida" not in dados:
            return resposta_json(400, {"erro": "Informe 'texto' ou 'concluida' para atualizar"})

        novo_texto = None
        if "texto" in dados:
            novo_texto, erro = validar_texto(
                dados["texto"], "O texto da tarefa não pode ficar vazio"
            )
            if erro:
                return erro

        if "concluida" in dados and not isinstance(dados["concluida"], bool):
            return resposta_json(400, {"erro": "O campo 'concluida' deve ser booleano"})

        try:
            with conectar_banco() as conn:
                linha = conn.execute(
                    "SELECT id, texto, concluida FROM tarefas WHERE id = ? AND usuario = ?",
                    (id_alvo, usuario),
                ).fetchone()
                if not linha:
                    return resposta_json(404, {"erro": "Tarefa não encontrada"})

                texto_final = novo_texto if novo_texto is not None else linha["texto"]
                concluida_final = (
                    1 if dados["concluida"] else 0
                ) if "concluida" in dados else linha["concluida"]

                conn.execute(
                    "UPDATE tarefas SET texto = ?, concluida = ? WHERE id = ? AND usuario = ?",
                    (texto_final, concluida_final, id_alvo, usuario),
                )
                tarefa_atualizada = {
                    "id": id_alvo,
                    "texto": texto_final,
                    "concluida": bool(concluida_final),
                }
        except sqlite3.Error:
            return resposta_json(500, {"erro": "Erro ao atualizar tarefa no banco de dados"})

        return resposta_json(200, tarefa_atualizada)

    if metodo == "DELETE":
        if rota not in ("/api/tarefas", "/api/tarefas/concluidas"):
            return resposta_json(404, {"erro": "Rota não encontrada"})

        usuario = obter_usuario_autenticado(cabecalho_cookie)
        if not usuario:
            return resposta_json(401, {"erro": "Faça login para continuar"})

        if rota == "/api/tarefas/concluidas":
            try:
                with conectar_banco() as conn:
                    cursor = conn.execute(
                        "DELETE FROM tarefas WHERE usuario = ? AND concluida = 1",
                        (usuario,),
                    )
                return resposta_json(200, {"ok": True, "removidas": cursor.rowcount})
            except sqlite3.Error:
                return resposta_json(500, {"erro": "Erro ao limpar tarefas no banco de dados"})

        id_alvo, erro = obter_id_query(query_string)
        if erro:
            return erro

        try:
            with conectar_banco() as conn:
                cursor = conn.execute(
                    "DELETE FROM tarefas WHERE id = ? AND usuario = ?",
                    (id_alvo, usuario),
                )
                if cursor.rowcount == 0:
                    return resposta_json(404, {"erro": "Tarefa não encontrada"})
        except sqlite3.Error:
            return resposta_json(500, {"erro": "Erro ao remover tarefa no banco de dados"})

        return resposta_json(200, {"ok": True})

    return resposta_json(405, {"erro": "Método não permitido"})


def application(environ, start_response):
    """Ponto de entrada WSGI (para servidores como PythonAnywhere)."""
    metodo = environ.get("REQUEST_METHOD", "GET").upper()
    rota = environ.get("PATH_INFO", "/") or "/"
    query_string = environ.get("QUERY_STRING", "")
    cabecalho_cookie = environ.get("HTTP_COOKIE", "")
    content_length = environ.get("CONTENT_LENGTH", "0")
    entrada = environ.get("wsgi.input")

    def ler_bytes(tamanho):
        return entrada.read(tamanho) if entrada and tamanho > 0 else b""

    status, cabecalhos, corpo = processar_requisicao(
        metodo, rota, query_string, cabecalho_cookie, content_length, ler_bytes
    )
    frase = HTTPStatus(status).phrase
    start_response(f"{status} {frase}", cabecalhos)
    return [corpo]


class ServidorSimples(BaseHTTPRequestHandler):
    """Adaptador local usando ThreadingHTTPServer."""

    def _despachar(self, metodo):
        caminho, _, query_string = self.path.partition("?")
        cabecalho_cookie = self.headers.get("Cookie", "")
        content_length = self.headers.get("Content-Length", "0")

        status, cabecalhos, corpo = processar_requisicao(
            metodo, caminho, query_string, cabecalho_cookie, content_length, self.rfile.read
        )
        self.send_response(status)
        for chave, valor in cabecalhos:
            self.send_header(chave, valor)
        self.end_headers()
        self.wfile.write(corpo)

    def do_GET(self):
        self._despachar("GET")

    def do_POST(self):
        self._despachar("POST")

    def do_PATCH(self):
        self._despachar("PATCH")

    def do_DELETE(self):
        self._despachar("DELETE")


inicializar_banco()


if __name__ == "__main__":
    inicializar_banco()
    servidor = ThreadingHTTPServer((HOST, PORTA), ServidorSimples)
    print(f"Servidor rodando em http://{HOST}:{PORTA} (banco: {ARQUIVO_BANCO})")
    if HOST == "127.0.0.1":
        print("Dica: para abrir no iPhone na rede Wi-Fi, execute: HOST=0.0.0.0 python3 app.py")
    print("Para parar o servidor, pressione Ctrl + C no terminal.")
    try:
        servidor.serve_forever()
    except KeyboardInterrupt:
        print("\nServidor encerrado.")
        servidor.server_close()
