# Histórico de versões

## 1.4.0 — Financeiro por lançamentos, estornos e categorias

- Criadas as categorias ETU, ETO, ETN e ETR, com migração de street para ETR e dealership para ETN.
- Configurações administrativas de comissão independentes para as quatro categorias.
- Migração das taxas antigas para ETR e ETN; ETU e ETO iniciam em 0%.
- Comissão adquirida quando o pedido é integralmente quitado; pedidos parciais não geram comissão devida.
- Pagamentos e estornos passam a ser lançamentos separados, auditáveis e vinculados ao pedido.
- Migração dos pedidos antigos marcados como pagos para o novo histórico de pagamentos, sem duplicação em reinicializações.
- Cancelamento permite registrar estorno parcial ou total; pagamentos originais e comissão já adquirida são preservados.
- Edição de valores e transferência de vendedor bloqueadas após movimentações financeiras.
- Financeiro e painel inicial passam a compartilhar gráficos mensais de vendas, recebimentos e estornos.
- Relatórios Excel e PDF ampliados com categoria e informações financeiras.

## 1.3.0 — Pedidos, permissões e gestão de comissões

- Consolidação das vendas como pedidos com múltiplos serviços e descontos por item e gerais.
- Busca por nome para selecionar clientes e serviços no cadastro/edição do pedido.
- Pedidos visíveis a todos os usuários autenticados; edição e ações operacionais restritas ao administrador ou vendedor responsável.
- Filtros por situação, pagamento, entrega, cancelamento e responsável; cancelados ocultos por padrão e preservados no histórico do cliente.
- Cancelamento exige motivo; transferência de responsável é exclusiva do administrador.
- Alterar o total de um pedido já marcado como pago faz o pagamento voltar para "A receber", evitando manter um estado financeiro inconsistente.
- Comissão calculada pelo pedido confirmado; administrador pode baixar várias comissões no Financeiro, com total dinâmico da seleção.
- Vendedor visualiza apenas o total de suas comissões pendentes do mês, sem acesso aos valores individuais de outros vendedores.
- Cadastro administrativo de usuários com nome completo obrigatório e dados de contato/documento opcionais; funcionário visualiza apenas seu próprio perfil e altera telefone, e-mail, foto e senha.
- Migração compatível com a base anterior: colunas de usuários e pedidos adicionadas sem apagar registros; vendas antigas são preservadas como pedidos vendidos.

## 1.2.0 — Pedidos, permissões e comissão por pedido

- Pedidos agrupam vários serviços e começam em situação Em aberto; a venda só entra nos indicadores após confirmação.
- Busca de clientes e serviços por nome com sugestões, sem listas longas no formulário.
- Edição de pedidos com inclusão, substituição e remoção de serviços, descontos por linha e desconto geral.
- Visualização de pedidos para todos os usuários autenticados; edição, confirmação, pagamento, entrega e cancelamento restritos ao administrador ou vendedor responsável.
- Filtros por Em aberto, Vendidos, Entregues, A receber, Pagos, Cancelados e Todos; cancelados ficam fora da lista padrão e permanecem no histórico do cliente.
- Cancelamento exige motivo; transferência do vendedor responsável é exclusiva do administrador.
- Comissão calculada pelo pedido confirmado, sem baixa individual na tela do pedido; administrador pode marcar várias comissões como pagas no Financeiro, com total da seleção.
- Vendedor visualiza somente o total de comissão gerado pelos próprios pedidos no mês.
- Cadastro de usuários passa a incluir nome completo obrigatório e telefone/e-mail/CPF opcionais; CPF não pode se repetir.
- Administrador pode visualizar/editar dados de todos os usuários; cada funcionário visualiza os próprios dados, atualiza telefone/e-mail, foto e senha.
- Migração automática adiciona os novos campos sem apagar pedidos e usuários existentes; pedidos legados são classificados como vendidos.

## 1.0.2 — Correção do bloqueio na migração SQLite no Windows

- Corrigido o fechamento das conexões SQLite durante a migração do banco antigo para a pasta externa.
- O arquivo temporário agora usa um nome exclusivo por processo, reduzindo colisões em inicializações simultâneas.
- Corrigido o fechamento das conexões no gerador de backup para evitar bloqueios ao remover arquivos temporários no Windows.
- O banco antigo permanece preservado; a migração continua sem sobrescrever um banco externo já existente.

## 1.0.1 — Separação entre código e dados

- Banco SQLite movido para uma pasta externa configurada por DATA_DIR.
- Fotos de perfil e documentos guardados fora do repositório Git.
- Migração automática e não destrutiva do banco/fotos/documentos da estrutura anterior, quando a pasta externa ainda não contém esses dados.
- Chave SECRET_KEY passou a ser obrigatória; não há mais chave padrão previsível.
- Criado backup_data.py e o atalho backup_dados.bat para gerar snapshots e arquivos de backup.
- Atualizado .gitignore para ignorar banco, dados, uploads, documentos, backups e segredos.
- Atualizado o inicializador do Windows para selecionar o ambiente virtual disponível.
