# DragonServiceManeger — versão 1.0

Primeira versão integrada de gestão de clientes, veículos, vendas, pagamentos registrados, comissões, entregas, usuários, PDFs e relatórios Excel.

> O pagamento é registrado apenas para controle interno. O sistema não cobra, recebe, processa cartão ou integra com bancos/maquininhas.

## Funcionalidades desta versão

### Acesso e usuários
- Perfis Administrador e Vendedor.
- Primeiro administrador criado por `create_user.py`.
- Novos usuários criados pelo administrador com senha temporária `123456`.
- Troca obrigatória da senha temporária no primeiro login.
- Administrador pode alterar perfis, desativar/reativar usuários e redefinir senha.
- Foto de perfil e troca de senha na área Minha conta.

### Clientes e veículos
- Nome e telefone são obrigatórios.
- CPF/CNPJ e e-mail são opcionais.
- Um cliente pode ter vários veículos.
- Para cadastrar um veículo: modelo, cor e pelo menos placa ou chassi.
- Pesquisa, edição e histórico de vendas/serviços por cliente.

### Serviços e vendas
- Catálogo de serviços administrado em Configurações.
- O catálogo começa vazio, sem serviços fictícios pré-cadastrados.
- Cadastro, alteração de preço e ativação/desativação de serviços.
- Venda vinculada a cliente e veículo.
- Data da venda e previsão de entrega.
- Desconto em reais por linha de serviço e desconto geral em reais.
- A venda grava o nome e o preço praticados, preservando o histórico mesmo se o catálogo for alterado depois.
- Geração de PDF da contratação.

### Pagamentos e financeiro
- Registro teórico: A pagar ou Pago.
- Formas registráveis: À vista/Dinheiro, Pix, Crédito (1 a 24 parcelas) e Débito.
- Não existe integração com adquirente, Pix ou banco; o pagamento acontece fora do site.
- Indicadores de total vendido, recebido e a receber.
- Comissões padrão configuráveis pelo administrador: cliente de rua (10%) e concessionária (5%).
- A comissão é calculada sobre o total líquido da venda e a taxa usada fica gravada na própria venda.
- Administrador acompanha ranking de vendedores e comissão pendente; pode marcar comissão como paga.
- Vendedor consulta seus números e suas comissões.
- Controle de previsão e confirmação da entrega.

### Relatórios
- Exportação de vendas para Excel (.xlsx), somente para administradores.
- PDF da venda disponível para o responsável pela venda e para administradores.

## Instalação no Windows

Abra a pasta do projeto no VS Code. O terminal deve estar na mesma pasta de `app.py`.

```powershell
python -m venv venv
.\venv\Scripts\Activate.ps1
pip install -r requirements.txt
```

Copie `.env.example` para `.env`. Gere uma chave secreta:

```powershell
python -c "import secrets; print(secrets.token_hex(32))"
```

Cole o valor no campo `SECRET_KEY` do arquivo `.env`.

Crie o primeiro administrador (somente uma vez, em uma instalação vazia):

```powershell
python create_user.py
```

O primeiro administrador recebe a senha temporária `123456` e deverá alterá-la no primeiro login.

Inicie o site:

```powershell
python app.py
```

No próprio computador, abra `http://127.0.0.1:5000`.

### Acessar pelo celular ou tablet na mesma rede Wi-Fi

1. Deixe o programa `python app.py` aberto no computador que será o servidor.
2. No Windows, abra o Prompt de Comando e execute `ipconfig`.
3. Localize o **Endereço IPv4** da conexão Wi-Fi/Ethernet (por exemplo, `192.168.0.25`).
4. No celular/tablet conectado ao mesmo Wi-Fi, abra `http://192.168.0.25:5000`, substituindo pelo IPv4 real do computador.
5. Se o Firewall do Windows perguntar, permita o acesso somente em redes privadas/confiáveis.

Não feche o terminal nem desligue o computador servidor enquanto a equipe estiver usando o site. Esta configuração é para rede local; não encaminhe a porta 5000 para a internet.

## Uso inicial sugerido

1. Entre como administrador e altere a senha temporária.
2. Acesse Configurações e cadastre os serviços e preços reais.
3. Confira as comissões padrão de cliente de rua e concessionária.
4. Acesse Usuários e crie vendedores. A senha inicial de cada novo usuário será `123456` e deverá ser trocada no primeiro login.
5. Cadastre clientes e seus veículos.
6. Registre vendas, serviços, descontos, forma de pagamento registrada e previsão de entrega.
7. Baixe o PDF da contratação e acompanhe os indicadores no Painel/Financeiro.

## Atualização a partir da etapa 4

1. Faça uma cópia de segurança da pasta `instance` (principalmente `autoservice.db`) e do arquivo `.env`.
2. Extraia esta versão em uma pasta nova ou substitua o código anterior, sem apagar a pasta `instance`.
3. Se usar uma pasta nova, copie a pasta `instance` antiga para dentro dela.
4. Instale as dependências desta versão com `pip install -r requirements.txt`.
5. Inicie com `python app.py`. A aplicação adiciona as novas colunas de usuário e cria as novas tabelas automaticamente.
6. Não execute `create_user.py` se já existir administrador no banco.

A coluna CPF/CNPJ era obrigatória na versão anterior. Para manter compatibilidade com esse banco, novos cadastros sem documento recebem um identificador interno invisível na tela. Isso permite que o campo seja opcional sem apagar nem reconstruir os registros antigos.

## Estrutura do projeto

```text
DragonServiceManeger_V1/
├── app.py                  # Inicialização, configurações e migração simples
├── create_user.py          # Criação do primeiro administrador
├── extensions.py           # Extensões Flask compartilhadas
├── models/                 # Tabelas e relacionamentos do banco
├── routes/                 # Rotas separadas por módulo
├── services/               # Geração de PDF, Excel e configurações
├── templates/              # Páginas HTML/Jinja
├── static/
│   ├── css/style.css       # Layout responsivo mobile-first
│   ├── js/app.js           # Interações do formulário
│   └── img/                # Identidade visual DragonService
├── instance/               # Banco SQLite e documentos locais
└── requirements.txt        # Bibliotecas do projeto
```

## Regras importantes e limitações conhecidas

- Descontos são informados em reais (R$), tanto por serviço quanto no total da venda.
- A comissão é calculada sobre o total após os descontos.
- A taxa de comissão é uma fotografia da configuração no momento da venda; mudanças posteriores não recalculam vendas antigas.
- Nesta versão, pagamento é integral (pago ou pendente), com registro da forma de pagamento. Não há controle de recebimentos parciais nem contas/parcelas a receber individualizadas. As parcelas de crédito indicam apenas quantas vezes a compra foi registrada no cartão.
- A exportação Excel inclui o histórico de todas as vendas e campos de controle financeiro.
- A foto de perfil aceita PNG, JPG, JPEG ou WEBP de até 3 MB.
- O banco SQLite é local ao computador onde o servidor está rodando. Para uso simultâneo por vários dispositivos na mesma rede, execute o servidor uma única vez no computador principal e acesse pelo IPv4 dele.
- Esta versão usa Waitress para servir a aplicação na rede local. Antes de disponibilizar o site na internet, será necessário configurar domínio, HTTPS, chave secreta forte, backups externos, armazenamento seguro de fotos/documentos e infraestrutura de produção.
