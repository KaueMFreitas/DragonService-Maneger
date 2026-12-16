# DragonServiceManeger — versão 1.0.1 (dados externos)

Esta edição separa o **código do sistema** dos **dados da empresa**. O código pode ser atualizado pelo GitHub sem colocar o banco SQLite, as fotos, os documentos ou os backups no repositório.

## Regra principal

- Código: fica na pasta do projeto e pode ser enviado ao GitHub.
- Dados: ficam por padrão em uma pasta irmã chamada `DragonServiceManeger-Dados`, fora da pasta do projeto.
- O `.env` é local e privado; nunca deve ser enviado ao GitHub.
- Os backups ficam dentro da pasta externa de dados, em `backups/`.

Exemplo no Windows:

```text
C:\Projetos\
├── DragonServiceManeger_V1\       # Código / repositório Git
│   ├── app.py
│   ├── models\
│   ├── routes\
│   ├── templates\
│   ├── static\
│   ├── .env                       # Privado; não enviar ao GitHub
│   └── requirements.txt
│
└── DragonServiceManeger-Dados\    # Dados privados; fora do Git
    ├── autoservice.db
    ├── uploads\profiles\
    ├── documents\
    └── backups\
```

## 1. Instalação no Windows

Abra a pasta do projeto no VS Code. No terminal:

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Copie `.env.example` para `.env`:

```powershell
Copy-Item .env.example .env
```

Gere uma chave secreta:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

Abra `.env` e substitua `SECRET_KEY` pelo resultado. Não compartilhe esse arquivo. A aplicação agora **não inicia** se a chave estiver ausente ou continuar com o texto de exemplo.

O caminho padrão dos dados já está definido em `.env.example`:

```env
DATA_DIR=../DragonServiceManeger-Dados
```

Isso cria a pasta de dados como irmã da pasta do código. Você pode informar um caminho absoluto, por exemplo `C:/DragonServiceManeger-Dados`.

Crie o primeiro administrador, somente em uma instalação nova:

```powershell
python create_user.py
```

Inicie o sistema:

```powershell
python app.py
```

O terminal informa o caminho efetivo do banco, das fotos e dos backups.

## 2. Migração automática da instalação anterior

Se a aplicação encontrar `instance/autoservice.db` na pasta antiga e ainda não existir `autoservice.db` na pasta externa configurada, ela faz uma cópia consistente usando a API de backup do SQLite. Também copia fotos antigas de `static/uploads/profiles/` e documentos de `instance/documents/` que ainda não existam na pasta externa.

A aplicação **não apaga** o banco ou os arquivos antigos. Depois de iniciar, confira no terminal a linha `Banco de dados:` e valide clientes/vendas antes de remover qualquer cópia antiga. Recomendamos fazer uma cópia manual da pasta antiga antes da primeira inicialização desta versão.

Se o banco já existir na pasta externa, ele será preservado; a migração não o sobrescreve.

## 3. Backup dos dados

Com as dependências instaladas, execute:

```powershell
python backup_data.py
```

O script cria um ZIP em `DragonServiceManeger-Dados/backups/` contendo:
- snapshot consistente do banco SQLite;
- fotos de perfil;
- documentos guardados na pasta externa.

O `.env` **não** entra no ZIP porque contém segredos. Guarde-o separadamente em um local privado, como um cofre de senhas ou mídia protegida. Mantenha pelo menos uma cópia dos backups em outro dispositivo/local; backup no mesmo disco não protege contra falha ou roubo do computador.

## 4. Uso em casa e no trabalho

O computador da empresa deve ser o único servidor com o banco oficial em uso. Configure nele:

```env
DATA_DIR=../DragonServiceManeger-Dados
```

No computador de casa, use uma cópia de desenvolvimento do código e um banco separado, por exemplo:

```env
DATA_DIR=../DragonServiceManeger-Dados-DEV
```

Não copie o banco oficial para o GitHub nem mantenha o mesmo arquivo SQLite sincronizado pelo OneDrive/Google Drive. Para testar em casa, use dados fictícios. O banco oficial permanece no computador da empresa até uma migração planejada para hospedagem.

## 5. Atualizar o código na empresa sem substituir os dados

1. Pare o servidor com `CTRL+C`.
2. Faça um backup com `python backup_data.py`.
3. Atualize o repositório pelo GitHub Desktop (`Fetch origin` e `Pull origin`).
4. Execute `pip install -r requirements.txt`.
5. Confira se `.env` continua no diretório do projeto e se `DATA_DIR` aponta para a pasta externa correta.
6. Inicie com `python app.py` ou `iniciar_sistema.bat`.
7. Confira no terminal os caminhos de dados e teste login, clientes e vendas.

Como o banco, as fotos e os documentos ficam fora do repositório, um `git pull` normal não os substitui. Entretanto, nunca use comandos como `git clean -fdx` na pasta de produção; eles podem remover arquivos ignorados. Não apague nem substitua a pasta externa de dados.

Se uma versão futura alterar tabelas do banco, será necessário executar a migração de banco correspondente. Não substitua manualmente o banco por um vazio.

## 6. Fotos de perfil

As fotos agora são salvas fora do código em `DATA_DIR/uploads/profiles/`. O navegador as solicita por uma rota autenticada; os arquivos não ficam na pasta pública `static` do projeto.

## 7. O que esta separação protege — e o que não protege

Esta estrutura protege os dados de uma atualização normal do código pelo Git. Ela não criptografa automaticamente o banco, não substitui backups externos e não torna seguro expor o servidor de desenvolvimento à internet.

Para uso local, mantenha o servidor em rede privada/confiável e não encaminhe a porta 5000 no roteador. Antes de publicar na internet, configure HTTPS, servidor de produção, proteção adicional de autenticação, armazenamento e backups adequados.

## 8. Estrutura do código

```text
DragonServiceManeger_V1/
├── app.py
├── create_user.py
├── backup_data.py
├── extensions.py
├── models/
├── routes/
├── services/
├── templates/
├── static/                 # CSS, JavaScript e imagens da marca
├── .env.example
├── .gitignore
└── requirements.txt
```
