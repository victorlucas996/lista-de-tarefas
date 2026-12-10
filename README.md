# Lista de Tarefas

Aplicação simples para organizar tarefas individuais por usuário, construída apenas com bibliotecas nativas do Python no backend e HTML/CSS/JavaScript puros no frontend. Cada pessoa pode criar sua própria conta (usuário + senha/PIN) e manter sua lista separada no mesmo servidor, salva no banco de dados SQLite (`tarefas.db`).

## Como executar

1. Abra um terminal na pasta do projeto.
2. Execute:

   ```bash
   python3 app.py
   ```

   Para permitir acesso de outros dispositivos na mesma rede Wi-Fi (como um iPhone no Safari) ou trocar a porta (padrão `8000`):

   ```bash
   HOST=0.0.0.0 PORT=8000 python3 app.py
   ```

3. Acesse `http://127.0.0.1:8000` no computador (ou `http://IP_DO_PC:8000` no iPhone).
4. Para encerrar o servidor, pressione `Ctrl + C` no terminal.

Não é necessário instalar dependências externas.

## Testes

Para executar os testes automatizados com `unittest`:

```bash
python3 -m unittest discover -v
```

## Estrutura do projeto

- `app.py`: servidor HTTP (`ThreadingHTTPServer`), autenticação por sessão/cookie (`PBKDF2`) e API REST com SQLite.
- `index.html`: tela de login/cadastro, lista de tarefas, alternância de tema e favicon SVG.
- `style.css`: layout responsivo e suporte a tema claro/escuro.
- `tarefas.db`: banco de dados SQLite criado automaticamente com as tabelas `usuarios`, `sessoes` e `tarefas`.
- `test_app.py`: testes unitários, isolamento entre usuários e integração da API.

## Endpoints da API

- `GET /api/sessao` — verifica se há usuário autenticado.
- `POST /api/cadastro` — cria conta (`{"usuario": "...", "senha": "..."}`) e inicia sessão.
- `POST /api/login` — autentica usuário existente.
- `POST /api/logout` — encerra a sessão atual.
- `GET /api/tarefas` — lista apenas as tarefas do usuário autenticado.
- `POST /api/tarefas` — cria uma tarefa (`{"texto": "..."}`, até 300 caracteres).
- `PATCH /api/tarefas?id=<id>` — atualiza `texto` e/ou `concluida`.
- `DELETE /api/tarefas?id=<id>` — remove uma tarefa específica.
- `DELETE /api/tarefas/concluidas` — remove todas as tarefas concluídas do usuário.

## Como hospedar grátis no PythonAnywhere

1. Crie uma conta gratuita em `pythonanywhere.com` (plano *Beginner*).
2. Na aba **Files** (ou via **Consoles → Bash** com `git clone`), envie os arquivos `app.py`, `index.html` e `style.css` para uma pasta, por exemplo `/home/SEU_USUARIO/lista-de-tarefas`.
3. Na aba **Web**, clique em **Add a new web app** → **Manual configuration** → escolha **Python 3.10+** (a versão mais recente disponível).
4. Em **Code → WSGI configuration file**, abra o arquivo e substitua o conteúdo por:

   ```python
   import sys

   path = "/home/SEU_USUARIO/lista-de-tarefas"
   if path not in sys.path:
       sys.path.insert(0, path)

   from app import application
   ```

5. Clique em **Reload** no topo da aba **Web** e acesse `https://SEU_USUARIO.pythonanywhere.com` no Safari do iPhone.
