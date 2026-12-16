# DragonServiceManeger — versão 1.4.0

Sistema web de gestão automotiva com clientes, veículos, pedidos com vários serviços, pagamentos, estornos, comissões por categoria e indicadores financeiros. Desenvolvido em Python/Flask, HTML, CSS, JavaScript e SQLite.

## Principais recursos da versão 1.4.0

### Categorias e comissões
- Quatro categorias de serviço: **ETU** — Estética de Usados; **ETO** — Estética da Oficina; **ETN** — Estética de Novos; **ETR** — Estética da Rua.
- Pedidos antigos são convertidos: street para **ETR** e dealership para **ETN**.
- As taxas antigas são transferidas: comissão de rua para ETR e comissão de concessionária para ETN. ETU e ETO começam em 0% e podem ser configuradas pelo administrador.
- O percentual aplicado fica registrado no pedido. Alterar a configuração não altera automaticamente a taxa dos pedidos já confirmados.
- A comissão só é adquirida quando o pedido fica integralmente pago. Pagamento parcial não libera comissão.
- Se uma venda totalmente paga for cancelada ou estornada depois, a comissão já adquirida continua pertencendo ao vendedor. A baixa da comissão continua sendo feita pelo administrador.

### Financeiro, pagamentos e estornos
- Cada pagamento é registrado como um lançamento separado, com valor, data, forma de pagamento, parcelas no crédito, observação e responsável pelo registro.
- O sistema aceita pagamentos parciais e calcula o saldo a receber a partir dos lançamentos.
- Estornos parciais e totais são registros independentes, com valor, data, motivo e responsável.
- O sistema impede estorno acima do valor líquido recebido e impede registrar pagamento acima do saldo pendente.
- Os pagamentos originais nunca são apagados ao registrar um estorno.
- Cancelamento exige motivo e permite registrar um estorno no mesmo formulário. O valor padrão do estorno é zero para os casos sem devolução.
- Administrador pode registrar novos estornos em pedidos vendidos ou cancelados.
- Pedidos com movimentações financeiras não podem ter seus serviços ou valores editados nem ser transferidos para outro vendedor, preservando o histórico.

### Indicadores e gráficos
- Painel inicial e Financeiro compartilham um gráfico dos últimos seis meses, com vendas confirmadas, recebimentos e estornos.
- Indicadores distinguem total vendido, recebido líquido, estornado e saldo a receber.
- Pedidos cancelados saem dos totais de vendas ativas, mas os pagamentos, estornos e comissões adquiridas continuam nos registros financeiros.
- O relatório Excel e o PDF do pedido exibem categoria e informações de recebimentos/estornos.

### Pedidos e vendas
- Cada pedido agrupa vários serviços, descontos por item e desconto geral.
- Pedidos novos começam **Em aberto**. Só entram como venda após confirmação.
- Todos os usuários autenticados podem visualizar pedidos. Somente administrador ou vendedor responsável pode executar as ações permitidas.
- Filtros por situação, categoria e vendedor.
- Cancelados permanecem disponíveis no filtro e no histórico do cliente.

### Usuários e privacidade
- Nome completo e usuário de acesso são obrigatórios; telefone, e-mail e CPF são opcionais.
- Administrador visualiza e edita dados de todos os usuários.
- Cada funcionário visualiza somente o próprio perfil e pode atualizar telefone, e-mail, foto e senha.
- Novos usuários recebem senha temporária e precisam alterá-la no primeiro acesso.

## Instalação / atualização

1. Faça um backup completo da pasta externa configurada por DATA_DIR antes de atualizar.
2. Preserve o .env; nunca envie esse arquivo ao GitHub.
3. Atualize somente o código do projeto.
4. Ative o ambiente virtual e execute pip install -r requirements.txt.
5. Inicie pelo iniciar_sistema.bat ou python app.py.

Na primeira inicialização desta versão, a migração:
- cria as tabelas de pagamentos e estornos;
- converte as categorias antigas para ETN/ETR;
- transfere as duas taxas de comissão antigas para ETN/ETR;
- cria um lançamento de pagamento para cada pedido antigo marcado como pago, sem duplicar lançamentos em reinicializações;
- recalcula os valores de comissão dos pedidos históricos conforme a regra de quitação integral, usando o percentual registrado em cada pedido.

A migração não apaga os pedidos nem os pagamentos antigos. **Faça e confira o backup antes de atualizar a base de produção.** A migração deve ser validada primeiro em uma cópia do banco real.

## Banco e arquivos privados

Configure DATA_DIR no .env para apontar para uma pasta externa ao repositório Git. O banco autoservice.db, fotos, documentos e backups permanecem nesse local. Não sincronize o SQLite ativo por Git, OneDrive ou Google Drive.

## Estrutura do projeto

- models/: tabelas e relacionamentos.
- routes/: páginas, formulários e permissões.
- services/: cálculos financeiros, PDF, Excel e configurações.
- templates/: HTML/Jinja das páginas.
- static/css/: aparência e responsividade.
- static/js/: interações do sistema.
- app.py: configuração do Flask e inicialização.

## Segurança e operação

- Use SECRET_KEY forte e privada.
- Mantenha .env, DATA_DIR, banco, uploads e backups fora do GitHub.
- O site registra pagamentos externos; não processa transações financeiras.
- O banco SQLite pode atender um piloto pequeno. Avalie PostgreSQL se houver aumento de gravações concorrentes ou da escala de uso.
