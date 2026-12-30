# One small server running the Docker Compose demo, plus a budget alert.
# Costs money while it exists. `terraform destroy` removes everything.

terraform {
  required_version = ">= 1.10"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 6.0"
    }
  }
}

variable "region" {
  type    = string
  default = "us-east-1"
}

variable "aws_account_id" {
  type        = string
  description = "The personal AWS account. Terraform stops if the credentials belong to another one."
  validation {
    condition     = can(regex("^[0-9]{12}$", var.aws_account_id))
    error_message = "Must be the 12-digit account ID."
  }
}

variable "alert_email" {
  type        = string
  description = "Where AWS sends budget warnings."
}

variable "monthly_budget_usd" {
  type    = number
  default = 10
}

# Never the default profile: without a profile named "personal", Terraform stops with an error.
provider "aws" {
  region              = var.region
  profile             = "personal"
  allowed_account_ids = [var.aws_account_id]

  default_tags {
    tags = { Project = "llm-relay" }
  }
}

# --- Money first: the server depends on this, so there is never a server without an alert ---

resource "aws_budgets_budget" "monthly" {
  name         = "llm-relay-monthly"
  budget_type  = "COST"
  limit_amount = var.monthly_budget_usd
  limit_unit   = "USD"
  time_unit    = "MONTHLY"

  dynamic "notification" {
    for_each = { ACTUAL = 50, FORECASTED = 100 }
    content {
      notification_type          = notification.key
      comparison_operator        = "GREATER_THAN"
      threshold                  = notification.value
      threshold_type             = "PERCENTAGE"
      subscriber_email_addresses = [var.alert_email]
    }
  }
}

# --- Network: web traffic in, no SSH ---

resource "aws_security_group" "web" {
  name        = "llm-relay-web"
  description = "HTTP and HTTPS in, everything out"
}

resource "aws_vpc_security_group_ingress_rule" "web" {
  for_each          = toset(["80", "443"])
  security_group_id = aws_security_group.web.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "tcp"
  from_port         = each.value
  to_port           = each.value
}

resource "aws_vpc_security_group_egress_rule" "all" {
  security_group_id = aws_security_group.web.id
  cidr_ipv4         = "0.0.0.0/0"
  ip_protocol       = "-1"
}

# --- Shell access goes through AWS Session Manager instead of an open SSH port ---

resource "aws_iam_role" "server" {
  name = "llm-relay-server"
  assume_role_policy = jsonencode({
    Version = "2012-10-17"
    Statement = [{
      Effect    = "Allow"
      Action    = "sts:AssumeRole"
      Principal = { Service = "ec2.amazonaws.com" }
    }]
  })
}

resource "aws_iam_role_policy_attachment" "session_manager" {
  role       = aws_iam_role.server.name
  policy_arn = "arn:aws:iam::aws:policy/AmazonSSMManagedInstanceCore"
}

resource "aws_iam_instance_profile" "server" {
  name = "llm-relay-server"
  role = aws_iam_role.server.name
}

# --- Server ---

data "aws_ssm_parameter" "ubuntu" {
  name = "/aws/service/canonical/ubuntu/server/24.04/stable/current/arm64/hvm/ebs-gp3/ami-id"
}

resource "aws_instance" "server" {
  ami                         = data.aws_ssm_parameter.ubuntu.insecure_value
  instance_type               = "t4g.small"
  associate_public_ip_address = true
  vpc_security_group_ids      = [aws_security_group.web.id]
  iam_instance_profile        = aws_iam_instance_profile.server.name
  user_data                   = file("${path.module}/setup.sh")
  depends_on                  = [aws_budgets_budget.monthly]

  credit_specification {
    cpu_credits = "standard" # slow down under heavy load instead of charging extra
  }
  metadata_options {
    http_tokens                 = "required"
    http_put_response_hop_limit = 1 # containers can't read the server's AWS credentials
  }
  root_block_device {
    volume_size = 20
    volume_type = "gp3"
    encrypted   = true
  }
  lifecycle {
    ignore_changes = [ami] # a new Ubuntu release shouldn't replace the server
  }
  tags = { Name = "llm-relay" }
}

output "url" {
  description = "Ready about 5 to 10 minutes after apply, once the server has built the images."
  value       = "https://${replace(aws_instance.server.public_ip, ".", "-")}.sslip.io"
}

output "shell" {
  value = "aws ssm start-session --profile personal --region ${var.region} --target ${aws_instance.server.id}"
}
