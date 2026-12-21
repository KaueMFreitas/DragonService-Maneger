# Etapa 7.4 — Cenários integrados dos fluxos

Executar somente no banco de testes. Não utilizar o banco de produção.

## Preparação
- Atualizar `feature/v3.0-multi-filial`.
- Confirmar `DATA_DIR` apontando para `DragonServiceManager-Testes`.
- Preparar duas filiais ativas (A e B), com preços de serviços.
- Preparar Administrador, Gerente A, Gerente B, Vendedor A e Vendedor B.
- Gerente A deve estar vinculado somente à A; Gerente B somente à B.

## 7.4.1 — Cadastro de clientes e funcionários por filial
1. Cadastrar cliente/veículo com vendedor A e reutilizar o cadastro centralizado em pedido autorizado.
2. Confirmar que pesquisa/listagem por filial não revela histórico de vendas de outra filial.
3. Criar vendedor e gerente escolhendo filial principal; conferir vínculo e histórico.
4. Tentar criar funcionário não administrador sem filial principal; deve ser recusado.
5. Alterar gerente para Administrador e conferir remoção auditada dos vínculos. Alterar Administrador para Gerente e conferir que não tem acesso até receber vínculos.

## 7.4.2 — Criar, editar e concluir pedidos
1. Criar pedido em A e confirmar origem/responsabilidade A.
2. Adicionar serviço disponível e tentar serviço indisponível na filial.
3. Editar pedido em aberto e conferir preservação de preços históricos.
4. Confirmar venda, pagamento parcial, quitação e entrega.
5. Tentar abrir/editar pedido fora do escopo; deve retornar HTTP 403.

## 7.4.3 — Transferir pedidos entre filiais
1. Solicitar transferência A → B por usuário autorizado em A sem vínculo em B.
2. Confirmar que Administrador global vê a fila e Gerente B vê somente solicitações para B.
3. Aprovar transferência; responsável/filial atual mudam para B, origem continua A.
4. Conferir que pagamentos anteriores permanecem na filial de recebimento; o titular e o valor da comissão permanecem preservados, e o histórico de comissão acompanha a filial atual do vendedor.
5. Conferir liberação da atribuição operacional para nova equipe em B.
6. Rejeitar outra transferência e confirmar que pedido/responsável não mudam.

## 7.4.4 — Recebimentos, pagamentos e estornos
1. Registrar recebimento e conferir `sale_payment.branch_id`.
2. Transferir pedido e registrar novo recebimento; cada um permanece em sua filial.
3. Cancelar lançamento incorreto com motivo, sem apagar registro.
4. Tentar cancelar/estornar recebimento fora do escopo; HTTP 403.
5. Estornar parcialmente e conferir filial do pagamento original.

## 7.4.5 — Cálculo e quitação de comissões
1. Confirmar pagamento integral antes da entrega: não deve adquirir comissão até a entrega.
2. Confirmar entrega antes do pagamento integral: não deve adquirir comissão até a quitação.
3. Quando pagamento e entrega estiverem confirmados, conferir comissão do vendedor responsável naquele momento e a taxa da categoria.
4. Criar pedido como Administrador/Gerente e transferir para vendedor antes da conclusão: a comissão deve ser do vendedor; se permanecer com Administrador/Gerente até a conclusão, não deve gerar comissão.
5. Transferir o pedido depois da aquisição: o destinatário e o valor da comissão não podem mudar.
6. Conferir que o criador original continua preservado em seller_id, independentemente do titular da comissão.
7. Atualizar o sistema com pedidos antigos que já possuem comissão pendente ou quitada: valores, destinatário histórico, quitações e auditoria devem ser preservados.
8. Quitar comissões pendentes e conferir total/itens/filial de origem.
9. Repetir quitação; não deve duplicar itens nem alterar histórico.

## 7.4.6 — Metas mensais e progresso
1. Confirmar que somente vendedores entram na apuração.
2. Pedido parcialmente pago não entra no progresso.
3. Pedido totalmente pago entra com valor líquido de descontos.
4. Alterar meta individual e voltar à universal no ciclo atual.
5. Gerência não pode ver vendedores com vendas quitadas fora de seu escopo.
6. Ciclo anterior deve fechar mesmo sem vendedores ativos.

## 7.4.7 — Relatórios financeiros e indicadores
1. Faturamento na filial de origem; histórico de comissões na filial principal atual do titular, preservando a origem da venda.
2. Recebimentos na filial do movimento; estornos na filial do pagamento original.
3. Saldo a receber na filial atualmente responsável.
4. Comparar painel financeiro, dashboard e exportações com filtros de filial/vendedor/período.
5. Usuário sem permissão de exportação recebe HTTP 403.
6. Transferir um vendedor da filial A para B com comissões pagas e pendentes: todo o histórico, totais acumulados e quitações devem aparecer no financeiro da filial B; deixar de aparecer no escopo financeiro da filial A; a filial de origem de cada venda e dos itens de quitação permanece preservada, sem duplicar ou apagar registros.

## 7.4.8 — Permissões e isolamento entre filiais
1. Gerente A não abre pedido ou movimento financeiro da filial B por URL direta.
2. Gerente A não consulta/decide transferências destinadas a B.
3. Vendedor sem vínculo não abre pedido de outra filial.
4. Administrador global mantém acesso autorizado a todas as filiais.
5. Exceção individual não amplia escopo de filiais da Gerência.

## 7.4.9 — Fluxos ponta a ponta com perfis diferentes
1. Vendedor A cria pedido e Gerente A acompanha.
2. Pedido é transferido para B; Gerente B aprova e responsável de B assume.
3. Vendedor responsável confirma a entrega diretamente no pedido, sem ficha ou liberação operacional; conferir usuário, data e horário registrados.
4. Gerente B e Administrador também conseguem confirmar entregas dentro do próprio escopo; Gerente A e vendedor que deixou de ser responsável não conseguem confirmar pedido de B (HTTP 403).
5. Financeiro registra/estorna movimentos e quita comissão; validar histórico.
6. Gerências A/B, vendedor e Administrador conferem somente informações permitidas.

## Critérios de aprovação
- Os nove fluxos funcionam em conjunto sem erros inesperados.
- Valores, pagamentos, estornos, comissões e históricos permanecem consistentes.
- Origem, filial responsável e filial de cada movimento respeitam regras próprias.
- Nenhum usuário ultrapassa permissões ou escopo de filiais.
- Dashboard, financeiro e relatórios são consistentes com as regras de atribuição.
- A confirmação da entrega ocorre diretamente no pedido, sem dependência do setor Operacional, e mantém o histórico de cada confirmação.
