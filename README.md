# Lista de Tarefas

Aplicação simples para organizar tarefas, construída apenas com bibliotecas nativas do Python no backend e HTML/CSS/JavaScript puros no frontend. Permite adicionar, editar, concluir, reabrir, remover individualmente e limpar todas as tarefas concluídas. Os dados ficam salvos localmente em `tarefas.json`.

## Como executar

1. Abra um terminal na pasta do projeto.
2. Execute:

   ```bash
   python3 app.py
   ```

   Para usar outra porta (padrão `8000`), defina a variável de ambiente `PORT`:

   ```bash
   PORT=8080 python3 app.py
   ```

3. Acesse `http://127.0.0.1:8000` no navegador.
4. Para encerrar o servidor, pressione `Ctrl + C` no terminal.

Não é necessário instalar dependências externas.

## Testes

Para executar os testes automatizados com `unittest`:

```bash
python3 -m unittest discover -v
```

## Estrutura do projeto

- `app.py`: servidor HTTP (`ThreadingHTTPServer`), arquivos estáticos e API REST (`/api/tarefas`).
- `index.html`: estrutura da página, script da aplicação, alternância de tema e favicon SVG.
- `style.css`: layout responsivo e suporte a tema claro/escuro.
- `tarefas.json`: armazenamento local das tarefas.
- `test_app.py`: testes unitários e de integração da API.

## Endpoints da API

- `GET /api/tarefas` — lista todas as tarefas.
- `POST /api/tarefas` — cria uma tarefa (`{"texto": "..."}`, até 300 caracteres).
- `PATCH /api/tarefas?id=<id>` — atualiza `texto` e/ou `concluida`.
- `DELETE /api/tarefas?id=<id>` — remove uma tarefa específica.
- `DELETE /api/tarefas/concluidas` — remove todas as tarefas concluídas.
