# Hands-on walkthrough: build a classic 3-tier web application on AWS

This is the foundational AWS architecture: a load balancer in front, application servers behind it, a database at the back, with each tier able to talk **only** to the next one. You will build it with Terraform, understand every file, prove the network rules with automated tests, and then deploy and observe it.

Time: about 2 hours. Cost while running: an Application Load Balancer, a NAT gateway and a Multi-AZ RDS database are all billable. Plan to deploy, learn and `terraform destroy` the same day. You need Terraform 1.5+, the AWS CLI, Python 3.11+ (for the tests) and an AWS **lab** account.

---

## Step 0. Why three tiers (the one-minute version)

If one server handles web traffic, runs your code and stores your data, one bug or one breach exposes everything, and you can only scale everything together. Splitting by responsibility gives you:

| Tier | Job | Reachable from | Where it lives |
|---|---|---|---|
| Presentation | Accept internet traffic | The internet (HTTP 80) | Public subnets: load balancer, NAT gateway |
| Application | Run your code | **Only the load balancer** | Private subnets: Auto Scaling group |
| Data | Store data | **Only the application tier** on port 5432 | Isolated subnets, no internet route: RDS PostgreSQL |

---

## Step 1. Run the architecture tests before any cloud work

```powershell
git clone https://github.com/Maarioon/3-Tier-Web-Application-Architecture.git
cd 3-Tier-Web-Application-Architecture
python -m venv .venv; .\.venv\Scripts\Activate.ps1
pip install -r requirements-dev.txt
pytest -q
```

`tests/test_network_rules.py` reads the Terraform *text* in `terraform/security.tf` and asserts the architecture's promises:

- `test_ingress_rules_found`: the parser actually finds ingress rules (a guard so the other tests cannot pass by finding nothing).
- `test_db_and_app_ingress_never_use_cidr`: database and app ingress rules never use `cidr_ipv4`; they reference another **security group** instead. A CIDR range can be widened by mistake; a group reference means "only members of that group".
- `test_only_alb_is_open_to_internet`: the only rule that allows `0.0.0.0/0` is the load balancer's.
- `test_database_not_public`: the database is not publicly accessible.

This is **architecture as a test**: if someone later opens the database to the world, the build fails before anything is deployed.

---

## Step 2. The network (`terraform/network.tf`)

In order: one VPC, an internet gateway, three kinds of subnets across two availability zones (`public`, `app`, `database`), an Elastic IP and a NAT gateway, and three route tables:

| Route table | Default route | Effect |
|---|---|---|
| `public` | Internet gateway | Load balancer reachable from the internet |
| `app` | NAT gateway | App servers can reach the internet *outbound only* (OS updates, AWS APIs) |
| `database` | none | The database subnets have no path to or from the internet |

Two availability zones mean losing one data centre does not take the application down.

---

## Step 3. Security groups (`terraform/security.tf`): the real firewall

Three groups, written as a chain:

1. `alb`: ingress TCP 80 from the internet (`alb_http`), egress only to the app group (`alb_to_app`).
2. `app`: ingress on the app port **only from the `alb` group** (`app_from_alb`), egress HTTPS to the world (`app_https`, for package installs and the Secrets Manager API) and egress to the database group (`app_to_db`).
3. `db`: ingress 5432 **only from the `app` group** (`db_from_app`). No other rule.

Security groups are *stateful*: replies to allowed requests are automatically allowed, so you never write return rules. Everything not listed is denied.

---

## Step 4. The load balancer (`terraform/alb.tf`)

`aws_lb.web` is an Application Load Balancer in the public subnets with `drop_invalid_header_fields = true` (discards malformed HTTP headers that attackers use for request smuggling). `aws_lb_target_group.app` forwards to the app port and health-checks `GET /healthz` (needs HTTP 200, healthy after 2 successes, unhealthy after 3 failures, every 15 s). `deregistration_delay = 30` lets in-flight requests finish for 30 seconds before an instance is removed. `aws_lb_listener.http` listens on port 80 and forwards to the target group. For production add an HTTPS listener with an ACM certificate and redirect port 80 to it.

---

## Step 5. The application tier (`terraform/app.tf` and `app/user_data.sh.tftpl`)

- The AMI comes from a **public SSM parameter** (`/aws/service/ami-amazon-linux-latest/al2023-...`), so you always launch the latest Amazon Linux 2023 without hard-coding an image ID.
- IAM: a role the instances assume, with `AmazonSSMManagedInstanceCore` (shell access through Session Manager, no SSH keys) and one inline policy that lets it call `secretsmanager:GetSecretValue` on **exactly one secret**: the database credentials.
- `aws_launch_template.app`: instance type from a variable, IMDSv2 required (`http_tokens = "required"`, hop limit 1), an encrypted 20 GB gp3 root volume, and `user_data` rendered from the template with the port, secret ARN, DB host and region.
- `user_data.sh.tftpl` installs Python, writes a tiny HTTP server to `/opt/app/server.py` (`/healthz` returns `{"status": "ok"}`, anything else returns `web tier -> app tier -> data tier`), and registers it as a **systemd service** with `Restart=always` and the secret ARN and DB host as environment variables. A real application would replace the placeholder server and use these variables.
- `aws_autoscaling_group.app` spreads instances across the private subnets, attaches to the target group, and uses `instance_refresh` with a **rolling** strategy (minimum 50 % healthy) so a new launch template version is rolled out gradually.
- `aws_autoscaling_policy.cpu` is target tracking: keep average CPU near 55 %, adding or removing instances automatically.

---

## Step 6. The data tier (`terraform/data.tf`)

1. `random_password.db` generates the database password inside Terraform (never typed, never in a file you edit).
2. `aws_secretsmanager_secret.db` and `..._version.db` store the credentials as JSON for the app to fetch at runtime.
3. `aws_db_subnet_group.main` tells RDS to use only the isolated subnets.
4. `aws_db_instance.main` is PostgreSQL, Multi-AZ, encrypted, in the db security group. `skip_final_snapshot` defaults to true in `dev.tfvars` so a lab teardown is quick; set it to false for anything you care about.

Note the password also exists in Terraform **state**, so state must be encrypted and access-controlled (see the remote-state pattern in `Foundations-Infrastructure-as-Code`).

---

## Step 7. Deploy

```powershell
cd terraform
terraform init
terraform fmt -check
terraform validate
terraform plan -var-file=dev.tfvars -out tfplan      # if dev.tfvars exists; otherwise plan without it
aws sts get-caller-identity
terraform apply tfplan
terraform output alb_dns_name
```

RDS Multi-AZ takes roughly 10 to 20 minutes to create. When it finishes:

```powershell
curl http://<alb_dns_name>/
```

You should see the JSON `web tier -> app tier -> data tier`, served by one of your private instances through the load balancer.

---

## Step 8. Prove the tiers are isolated

1. **App not directly reachable:** the instances have no public IPs; the app security group only admits the load balancer.
2. **Self-healing:** in the EC2 console terminate one app instance. The target group marks it unhealthy, the Auto Scaling group launches a replacement, and `curl` keeps working through the surviving instance.
3. **Scaling:** use Session Manager to open a shell on an instance (`aws ssm start-session --target <instance-id>`) and run a CPU load (`yes > /dev/null &` a few times); within minutes the CPU policy adds instances. Kill the load and the group scales back.
4. **Database isolation:** in the console confirm the RDS instance has *Publicly accessible: No* and sits in subnets whose route table has no internet route.

---

## Step 9. Destroy

```powershell
terraform destroy -var-file=dev.tfvars
```

If RDS keeps a final snapshot, delete it from the console when you no longer need it.

## Make it your own

- Put HTTPS on the listener (ACM certificate) and redirect port 80.
- Replace the placeholder server with your application and read the DB secret in code via the AWS SDK.
- Add a WAF to the load balancer, and VPC flow logs.
- Add a read replica or `aws_db_instance` parameters for your workload.
- Extend `tests/test_network_rules.py` with a new rule whenever you add a security group rule: architecture tests are cheap and catch real mistakes.

## Troubleshooting

| Symptom | Cause | Fix |
|---|---|---|
| `curl` times out | Health checks not passing yet | Wait 3 to 5 minutes; check target group health in the console |
| Targets unhealthy | App not listening or security group mismatch | Session Manager into an instance and run `systemctl status app` |
| `terraform apply` fails on RDS | Subnets in one AZ, or reserved name | Use two AZs and a unique DB identifier |
| Instances cannot fetch the secret | Missing NAT route or IAM policy | Check the app route table and the inline policy ARN |
