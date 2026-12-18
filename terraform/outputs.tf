output "alb_dns_name" { value = aws_lb.web.dns_name }
output "db_secret_arn" { value = aws_secretsmanager_secret.db.arn }
output "subnets" {
  value = {
    public   = aws_subnet.public[*].id
    app      = aws_subnet.app[*].id
    database = aws_subnet.database[*].id
  }
}
