# Architecture

![Architecture](architecture.svg)

Traffic enters through the load balancer in the public subnets, is forwarded to the Auto Scaling Group in private subnets, and reaches the database only from the app security group. The database lives in subnets with no route to the internet.
