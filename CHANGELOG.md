# Histórico de versões

## 1.0.1 — Separação entre código e dados

- Banco SQLite movido para uma pasta externa configurada por `DATA_DIR`.
- Fotos de perfil e documentos guardados fora do repositório Git.
- Migração automática e não destrutiva do banco/fotos/documentos da estrutura anterior, quando a pasta externa ainda não contém esses dados.
- Chave `SECRET_KEY` passou a ser obrigatória; não há mais chave padrão previsível.
- Criado `backup_data.py` e o atalho `backup_dados.bat` para gerar snapshots e arquivos de backup.
- Atualizado `.gitignore` para ignorar banco, dados, uploads, documentos, backups e segredos.
- Atualizado o inicializador do Windows para selecionar o ambiente virtual disponível.
