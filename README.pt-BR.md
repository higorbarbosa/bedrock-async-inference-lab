# Hands-on | Inferência assíncrona no Amazon Bedrock com SQS, EventBridge e o padrão Claim Check

[English](README.md) · **Português (Brasil)**

Quando você envia um documento pela internet, o protocolo confirma que ele chegou. Dá para fechar a aba e voltar mais tarde para consultar o resultado. Essa conveniência muda o desenho de uma API que usa IA generativa. O que ela pode garantir enquanto o modelo ainda está trabalhando?

**Intermediário · 30 a 45 min · us-east-1 · Laboratório independente**

## Conhecendo o Claimline

O Claimline é uma aplicação web que ajuda uma equipe de seguros a revisar relatos de danos em veículos. Depois de uma chuva de granizo, chegam dezenas de relatos. O analista precisa identificar rapidamente o que aconteceu e quais informações ainda faltam.

O primeiro relato menciona um para-brisa quebrado e duas fotos. Há um orçamento do conserto? Sabemos a hora do incidente? O Nova Micro lê apenas um trecho do texto. A análise das fotos e as decisões sobre cobertura e pagamento ficam fora do exercício.

Você vai enviar o mesmo relato de duas formas. Na primeira, a página espera pelo resumo. Na segunda, você recebe um protocolo e pode voltar depois. Vamos medir quanto tempo o analista espera em cada caso.

## Arquitetura e fluxo de mensagens

![Os dois ícones de Lambda com o nome Jobs representam duas formas de acionar a mesma função.](architecture/claims-pt.png)

*Os dois ícones de Lambda com o nome Jobs representam duas formas de acionar a mesma função.* · [SVG editável](architecture/claims-pt.svg)

1. **Login.** O Amplify hospeda a página e o Cognito autentica o analista.

2. **Envio.** O navegador gera o ID. O API Gateway valida o JWT e encaminha POST /jobs para a função Jobs.

3. **Armazenamento.** Uma gravação condicional no DynamoDB reserva o ID. O S3 guarda o texto completo em `reports/<id>.txt`.

4. **Fila.** No modo assíncrono, a função envia para a Inbox apenas o ID e a chave do S3. Essa referência é o *claim check*. Quando o SQS aceita a mensagem, a API devolve 202.

5. **Consumo.** O Lambda consulta a Inbox e entrega uma mensagem por invocação à função Jobs. Falhas repetidas levam a mensagem à fila Failed.

6. **Resumo.** O consumidor recupera o relato e chama Converse. O caminho síncrono pula da etapa 3 para esta, na mesma invocação, mantendo a requisição aberta.

7. **Publicação.** Nos dois caminhos, a função salva o resumo no DynamoDB e envia SummaryReady ao EventBridge. O navegador consulta o resultado pela API.

8. **Distribuição.** A fila Review recebe uma tarefa, a função Audit registra o evento no CloudWatch Logs e o SNS entrega uma notificação à fila Mailbox. Você não precisa cadastrar um e-mail.

<details><summary>Diagrama de sequência</summary>

```mermaid
sequenceDiagram
    Client->>API: POST /jobs
    API->>Jobs: JWT validado
    Jobs->>DynamoDB: PutItem (condicional)
    Jobs->>S3: PutObject
    opt async
        Jobs->>Inbox: id + chave
        Jobs-->>API: 202
        API-->>Client: id
        Inbox->>Jobs: Mapeamento da fila
    end
    Jobs->>S3: GetObject
    Jobs->>Bedrock: Converse
    Bedrock-->>Jobs: resumo
    Jobs->>DynamoDB: COMPLETED
    Jobs->>EventBridge: SummaryReady
    EventBridge->>Audit: id
    EventBridge->>Review: id
    EventBridge->>SNS: id
    SNS->>Mailbox: id
    alt sync
        Jobs-->>API: 200
        API-->>Client: resumo
    else async
        Client->>API: GET /jobs/{id}
        API->>Jobs: id
        Jobs->>DynamoDB: GetItem
        Jobs-->>API: status
        API-->>Client: status
    end
```

</details>

## Pré-requisitos

- Conta de testes na AWS com CloudShell em **US East (N. Virginia)**. O ambiente já inclui Git, Python 3 e boto3. Nenhum outro lab ou instalação local é necessário.

- Permissão para criar e remover a [stack](code/stack.py), criar e passar funções IAM, publicar no Amplify, gerenciar o usuário de teste e consultar os recursos. Libere o perfil de inferência entre regiões dos EUA `us.amazon.nova-micro-v1:0` e as regiões de destino.

- Use apenas dados fictícios. A página de login é pública e todas as sessões autorizadas compartilham o histórico do laboratório.

**Custo.** Estime menos de US$ 1 para uma execução curta com as amostras e um único lote de 30. Esse valor é uma estimativa. Tokens, requisições, logs, armazenamento e hospedagem podem gerar cobranças. Remova a stack ao terminar.

## Hands-on

### 1. Crie o ambiente

#### Conhecendo a estrutura do projeto

📂 **bedrock-async-inference-lab/**<br>
├─ 📄 [`lab.py`](lab.py) — cria e inspeciona o ambiente<br>
├─ 📄 [`code/stack.py`](code/stack.py) — define a infraestrutura<br>
└─ 📄 [`code/handler.py`](code/handler.py) — processa solicitações

☁️ **O que vamos criar na AWS?**

A implantação começa com `lab.py create`. API Gateway e Lambda recebem solicitações. O S3 guarda os dados, o SQS enfileira referências e o DynamoDB acompanha o andamento. O EventBridge encaminha eventos.

Entre no console da AWS, selecione **us-east-1**, abra o **CloudShell** na barra superior e aguarde o terminal. Execute as linhas na ordem abaixo.

```bash
git clone https://github.com/higorbarbosa/bedrock-async-inference-lab.git
cd bedrock-async-inference-lab
ls -1
```

Confira se a listagem inclui `lab.py`. Se faltar, confira a pasta com `pwd` antes de continuar.

```bash
python3 lab.py create
```

Mantenha o diretório e o arquivo oculto `.live.json` até a limpeza. Ele guarda o identificador da stack. Se o terminal desconectar, volte à pasta e rode o comando abaixo.

```bash
python3 lab.py status
```

![Procure CREATE_COMPLETE ao lado do nome da stack. O sufixo será diferente na sua conta.](images/stack.png)

*Procure CREATE_COMPLETE ao lado do nome da stack. O sufixo será diferente na sua conta.*

### 2. Confira as duas entradas da função

Abra **CloudFormation → Stacks**, selecione a stack indicada no terminal e clique em **Resources**. Filtre por `AWS::ApiGatewayV2` e depois troque o filtro por `AWS::Lambda`.

![Um autorizador protege a rota de envio e as duas rotas de consulta.](images/api.png)

*Um autorizador protege a rota de envio e as duas rotas de consulta.*

![Poller conecta a Inbox à função Jobs. Audit é executada separadamente quando um resumo fica pronto.](images/lambda.png)

*Poller conecta a Inbox à função Jobs. Audit é executada separadamente quando um resumo fica pronto.*

```bash
python3 lab.py inspect
```

![Confira o estado Enabled, o lote de uma mensagem, a concorrência máxima de dois e os três destinos do EventBridge.](images/routes.png)

*Confira o estado Enabled, o lote de uma mensagem, a concorrência máxima de dois e os três destinos do EventBridge.*

O limite de concorrência vale para o mapeamento do SQS. A API ainda pode invocar Jobs enquanto dois consumidores trabalham na fila.

### 3. Publique o Claimline e entre na aplicação

Filtre os recursos por `AWS::Cognito`. O pool armazena o usuário e o cliente permite o login pelo navegador. O cadastro público está desativado.

![Pool e Client pertencem a esta instalação.](images/pool.png)

*Pool e Client pertencem a esta instalação.*

```bash
python3 lab.py user
```

Escolha uma senha exclusiva com pelo menos 16 caracteres, maiúsculas, minúsculas, número e símbolo. O terminal oculta a digitação. Quando aparecer **adjuster CONFIRMED**, publique os arquivos da aplicação.

```bash
python3 lab.py host
```

Abra a URL exibida depois de **SUCCEED**. Use **adjuster** e a senha que acabou de criar. Mantenha o relato de exemplo nas duas medições.

![A página é pública. Para consultar ou enviar relatos, é preciso entrar.](images/login.png)

*A página é pública. Para consultar ou enviar relatos, é preciso entrar.*

### 4. Aguarde o resumo

Escolha **Synchronous · wait for summary** e clique em **Submit report**. Leia o recibo abaixo do botão e o resumo em **Job details**. Dá para identificar as informações que o analista ainda precisa solicitar?

![O navegador esperou 1.192 ms pelo HTTP 200. O backend registrou 689 ms até o resumo.](images/sync.png)

*O navegador esperou 1.192 ms pelo HTTP 200. O backend registrou 689 ms até o resumo.*

Repetimos os testes durante as capturas. Seu histórico começa vazio. Acompanhe o ID do seu recibo, pois os contadores incluem todas as execuções.

### 5. Confirme o recebimento e consulte o resultado depois

Selecione **Asynchronous · queue for review** e envie novamente. O recibo mostra o que a API sabia quando respondeu. O painel à direita vem de uma consulta posterior e já pode exibir PROCESSING ou COMPLETED.

![O HTTP 202 chegou em 622 ms. O job cl-396d198b ainda estava em processamento quando a página o consultou.](images/accepted.png)

*O HTTP 202 chegou em 622 ms. O job cl-396d198b ainda estava em processamento quando a página o consultou.*

Clique em **Refresh** e selecione o ID correspondente em **Job history**. Você pode sair e voltar depois. O DynamoDB mantém o resultado disponível até a limpeza.

![O recibo continua mostrando QUEUED. O mesmo job terminou em 831 ms no backend.](images/summary.png)

*O recibo continua mostrando QUEUED. O mesmo job terminou em 831 ms no backend.*

A confirmação chegou 570 ms antes, mas o backend levou 142 ms a mais para gerar o resumo pela fila. O navegador mede a ida e volta do POST. O relógio do backend começa antes da gravação e inclui a espera na fila quando ela existe. Uma comparação isolada não prevê a latência de produção.

### 6. Repita a mesma solicitação

Clique em **Replay same ID**. Uma gravação condicional impede um novo envio com o mesmo ID. Com o mesmo texto e modo, a API devolve o estado gravado. Reutilizar o ID com outro texto ou modo resultaria em 409.

![Duplicate identifica o reenvio. O contador continua em uma tentativa.](images/duplicate.png)

*Duplicate identifica o reenvio. O contador continua em uma tentativa.*

O SQS pode entregar a mesma mensagem mais de uma vez. O consumidor pula a inferência de jobs concluídos. Entregas simultâneas e falhas entre gravações ainda exigem cuidado. Em produção, considere uma reserva condicional com expiração para o consumidor e um *outbox* transacional para publicar eventos.

### 7. Acompanhe um documento grande

Mantenha o modo assíncrono. Clique em **Large sample**, confira o tamanho e envie. Você também pode escolher um arquivo de texto fictício em UTF-8 com até 1.500.000 bytes.

![O objeto de 1.200.153 bytes tem uma referência curta, reports/cl-b96ee388.txt.](images/pointer.png)

*O objeto de 1.200.153 bytes tem uma referência curta, reports/cl-b96ee388.txt.*

A função [Jobs](code/handler.py) confere o SHA-256 do objeto no S3 com o valor registrado no envio. A API recebe o texto completo, então o tempo de upload ainda pesa. Só a chave do S3 e o ID passam pela Inbox. O consumidor lê o objeto e envia apenas os primeiros 4.000 caracteres ao Nova Micro para limitar o custo. Informações além desse trecho ficam de fora.

![Após Refresh, a mesma chave do S3 aparece junto ao resumo concluído.](images/large.png)

*Após Refresh, a mesma chave do S3 aparece junto ao resumo concluído.*

```bash
python3 lab.py files
```

![Compare uma chave em reports/ com o ID no DynamoDB. O comando mostra até oito objetos e oito registros.](images/files.png)

*Compare uma chave em reports/ com o ID no DynamoDB. O comando mostra até oito objetos e oito registros.*

### 8. Confira as três entregas

Filtre os recursos do CloudFormation por `AWS::Events`. O barramento personalizado recebe eventos de `lab.claims`. A regra Fanout distribui os eventos de conclusão sem incluir o texto do relato.

![Bus recebe o evento. Fanout seleciona os destinos.](images/bus.png)

*Bus recebe o evento. Fanout seleciona os destinos.*

```bash
python3 lab.py proof
```

![Review e Mailbox contêm mensagens de conclusão. REVIEW_READY vem da função Audit no CloudWatch Logs.](images/events.png)

*Review e Mailbox contêm mensagens de conclusão. REVIEW_READY vem da função Audit no CloudWatch Logs.*

O aceite do EventBridge por si só não comprova a entrega. O comando consulta uma mensagem por fila com visibilidade zero e a deixa disponível. Os IDs podem variar entre filas. Os logs podem demorar a aparecer.

### 9. Isole uma falha

Recarregue a página e entre novamente se necessário para recuperar a amostra curta. Escolha **Failure test · retry and dead-letter** e envie uma vez. Anote o ID. Esse modo provoca um erro antes da inferência. Ative **Auto refresh** ou clique em **Refresh** periodicamente.

```bash
python3 lab.py files
```

![O registro fault chegou a FAILED na segunda tentativa. Nenhum evento de conclusão foi aceito para ele.](images/attempt.png)

*O registro fault chegou a FAILED na segunda tentativa. Nenhum evento de conclusão foi aceito para ele.*

Selecione o ID com falha. O recibo à esquerda é sempre o do último envio. **Job details** acompanha a linha selecionada.

![O job selecionado já falhou duas vezes. O contador da DLQ ainda está em zero.](images/failed.png)

*O job selecionado já falhou duas vezes. O contador da DLQ ainda está em zero.*

O tempo limite da função é de 20 segundos. A fila oculta a mensagem recebida por 120 segundos. Após dois recebimentos sem sucesso, o SQS pode movê-la para Failed quando ela voltar a ficar disponível. Conte com cerca de quatro minutos ou mais desde o envio. Aproveite a espera para fazer a próxima etapa.

### 10. Envie 30 relatos de uma vez

```bash
python3 lab.py burst
```

O comando usa suas permissões do CloudShell para invocar a função Jobs diretamente com 30 eventos que simulam o POST. Ele testa a fila e o consumidor sem passar pelo API Gateway ou Cognito. Execute uma vez. Cada repetição pode gerar mais 30 chamadas ao modelo.

![A primeira leitura mostrou 28 na fila, um em processamento e um concluído. Dezoito segundos após essa leitura, os 30 estavam concluídos.](images/burst.png)

*A primeira leitura mostrou 28 na fila, um em processamento e um concluído. Dezoito segundos após essa leitura, os 30 estavam concluídos.*

O script conta apenas os IDs desse lote. **In flight** na página pode incluir mensagens invisíveis aguardando nova tentativa. Os contadores das filas são aproximados. Para contar todos os jobs desta pequena tabela, execute na pasta do lab.

```bash
TABLE=$(python3 -c 'import json; print(json.load(open(".live.json"))["name"])')
aws dynamodb scan --table-name "$TABLE" --select COUNT --consistent-read --region us-east-1
```

![Nossa tabela tinha 37 jobs, incluindo testes repetidos com IDs novos. O reenvio com o mesmo ID não criou outra linha.](images/count.png)

*Nossa tabela tinha 37 jobs, incluindo testes repetidos com IDs novos. O reenvio com o mesmo ID não criou outra linha.*

### 11. Confira a fila de mensagens não processadas

Atualize a página, selecione novamente o job com falha e desligue a atualização automática.

![Uma mensagem chegou à Failed. As duas filas de destino mostravam 36 entregas cada.](images/dlq.png)

*Uma mensagem chegou à Failed. As duas filas de destino mostravam 36 entregas cada.*

```bash
python3 lab.py proof
```

![Failed contém cl-cf0796c4 e a chave do S3. Compare o ID com a linha que falhou.](images/proof.png)

*Failed contém cl-cf0796c4 e a chave do S3. Compare o ID com a linha que falhou.*

Reenviar a amostra de falha sem alterações provocaria o mesmo erro. Investigue a causa antes de reprocessar mensagens.

### 12. Remova os recursos

Saia da aplicação e feche a aba. Espere os jobs ativos terminarem. No diretório original do CloudShell, confira o nome da stack antes da exclusão.

```bash
python3 lab.py status
python3 lab.py delete
python3 lab.py verify
```

O script apaga os objetos em `reports/` no bucket da stack e solicita a exclusão da infraestrutura. Confira **DELETE_COMPLETE** na stack e nos 33 recursos. Para resumir a contagem, use este comando opcional.

```bash
python3 lab.py verify | awk 'NR==1 || $2!="DELETE_COMPLETE" {print;next} {n++} END{print n,"deleted"}'
```

![O CloudFormation confirmou a remoção dos 33 recursos na nossa execução.](images/cleanup.png)

*O CloudFormation confirmou a remoção dos 33 recursos na nossa execução.*

Só depois da conferência, remova a cópia temporária se não houver alterações locais. Use um diretório novo para repetir o lab.

## Solução de problemas

- **AccessDenied** — Consulte o grupo de logs de Jobs no CloudWatch e verifique as permissões do perfil e do modelo nas regiões de destino. Criar a stack não testa o acesso ao modelo.

- **401 ou sessão expirada** — Entre novamente. Consulte o job anterior antes de reenviar, pois um novo envio gera outro ID.

- **QUEUED por vários minutos** — Execute `python3 lab.py inspect`, confira se Poller está ativo e procure ATTEMPT nos logs de Jobs. Se a Inbox estiver vazia, confira o objeto no S3 e a fila Failed antes de tentar novamente.

- **Limpeza interrompida** — Confira Events no CloudFormation e execute verify. Se a exclusão falhou, resolva a dependência indicada e repita delete na mesma pasta. Preserve o arquivo de inventário.

## Dicas para o exame · AIP-C01 · Skill 2.4.1

- **Quem gerencia o job?** Aqui a aplicação controla o ID, a fila e as tentativas. O consumidor espera a resposta síncrona de Converse. Com [StartAsyncInvoke](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_StartAsyncInvoke.html), o Bedrock devolve um ARN de invocação e grava a saída no S3 para modelos compatíveis. Confira o suporte do modelo antes de escolher.

- **Onde a fila ajuda?** A Inbox absorve picos. O EventBridge distribui os eventos de conclusão. A DLQ da Inbox cobre falhas de consumo nesse caminho. Falhas de entrega aos destinos do evento precisam de tratamento próprio.

- **Lote ou fila?** Cada uma das 30 solicitações gera uma inferência independente. Para um conjunto de dados que pode ser processado de uma vez, sem resposta imediata, avalie a [inferência em lote](https://docs.aws.amazon.com/bedrock/latest/userguide/batch-inference.html).

## Resumo

Se o analista precisa ler o resumo na hora, o caminho síncrono simplifica a interação. Se pode seguir para o próximo relato, o protocolo e o histórico permitem que a fila absorva os picos. Meça tanto a espera pela confirmação quanto o tempo até o resultado útil.

## Referências

- [Amazon Bedrock · Converse](https://docs.aws.amazon.com/bedrock/latest/APIReference/API_runtime_Converse.html)

- [AWS Lambda · Amazon SQS](https://docs.aws.amazon.com/lambda/latest/dg/services-sqs-configure.html)

- [Amazon EventBridge · Resource-based policies](https://docs.aws.amazon.com/eventbridge/latest/userguide/eb-use-resource-based.html)

- [Amazon Bedrock · Pricing](https://aws.amazon.com/bedrock/pricing/)

- [AWS Amplify · Pricing](https://aws.amazon.com/amplify/pricing/)

- [AWS Architecture Icons](https://aws.amazon.com/architecture/icons/)
