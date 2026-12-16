# DragonServiceManeger — versão 1.3.0

Sistema web de gestão automotiva com clientes, veículos, pedidos com vários serviços, controle financeiro, comissões por pedido e permissões de usuários. Desenvolvido em Python/Flask, HTML, CSS, JavaScript e SQLite.

## Principais recursos da versão 1.3.0

### Pedidos e vendas
- Cada venda é um **pedido** que agrupa vários serviços.
- Busca de clientes por nome/telefone/documento e de serviços por nome, com sugestões.
- Inclusão, substituição e remoção de serviços em pedidos, com desconto por item e desconto geral.
- Pedido novo começa como **Em aberto**. Somente ao confirmar passa a **Vendido** e gera comissão.
- Qualquer usuário autenticado pode visualizar pedidos. Somente administrador ou vendedor responsável pode editar, confirmar, cancelar, atualizar pagamento ou entrega.
- Filtros: ativos, em aberto, vendidos, entregues, a receber, pagos, cancelados e todos. Cancelados não aparecem na lista padrão, mas permanecem no filtro e no histórico do cliente.
- Cancelamento exige motivo. Administrador pode transferir a responsabilidade para outro vendedor ativo.
- Ao alterar o total de um pedido já marcado como pago, o sistema retorna o pagamento para **A receber**, pois o valor anterior não corresponde mais ao total atual.

### Financeiro e comissão
- Apenas pedidos confirmados como vendidos entram nos totais financeiros e indicadores.
- Comissão calculada automaticamente no momento da confirmação do pedido, usando a taxa correspondente ao tipo de cliente e congelando o percentual no pedido.
- Administrador pode selecionar vários pedidos no Financeiro para baixar as comissões; a página soma a seleção antes da confirmação.
- Vendedor vê somente o total de suas comissões pendentes no mês, sem acesso aos valores individuais de outros vendedores.

### Usuários e privacidade
- Nome completo e usuário de acesso são obrigatórios; telefone, e-mail e CPF são opcionais.
- Administrador visualiza e edita todos os dados dos usuários.
- Cada funcionário visualiza somente o próprio perfil e pode atualizar telefone, e-mail, foto e senha. Nome completo e CPF são gerenciados pelo administrador.
- Novos usuários recebem a senha temporária `123456` e precisam alterá-la no primeiro acesso.

## Instalação / atualização

1. Faça backup completo da pasta externa configurada por `DATA_DIR`.
2. Preserve o `.env` local; nunca envie esse arquivo ao GitHub.
3. Atualize somente o código do projeto.
4. Ative o ambiente virtual e execute `pip install -r requirements.txt`.
5. Inicie pelo `iniciar_sistema.bat` ou `python app.py`.

A inicialização adiciona colunas necessárias ao banco existente. Pedidos antigos são classificados como vendidos para preservar o histórico financeiro. A migração não apaga registros. Faça backup antes de atualizar.

## Banco e arquivos privados

Configure `DATA_DIR` no `.env` para apontar para uma pasta externa ao repositório Git. O banco `autoservice.db`, fotos, documentos e backups permanecem nesse local. Não sincronize o SQLite ativo por Git, OneDrive ou Google Drive.

## Estrutura do projeto

- `models/`: tabelas e relacionamentos do banco.
- `routes/`: páginas, formulários e permissões.
- `services/`: geração de PDF, exportação Excel e configurações.
- `templates/`: HTML/Jinja das páginas.
- `static/css/`: aparência e responsividade.
- `static/js/`: interações de busca, cálculo e seleção.
- `app.py`: configuração do Flask e inicialização.

Os arquivos incluem comentários em português para facilitar manutenção e aprendizado.

## Segurança e operação

- Use `SECRET_KEY` forte e privada.
- Mantenha `.env`, `DATA_DIR`, banco, uploads e backups fora do GitHub.
- O site registra pagamentos externos; não processa transações financeiras.
- Use rede privada e controlada no piloto local. Configure HTTPS e servidor de produção antes de expor o sistema à internet.
- O banco SQLite pode atender um piloto pequeno. Se vários usuários começarem a gravar dados simultaneamente ou o sistema for hospedado, avalie PostgreSQL.
