# Exercise: a simple blog site

**Brief:** sketch a blog. Identify what must be public-facing and what must hide behind a private subnet.

## Components

| Component | Tier | Public or private | Why |
|---|---|---|---|
| DNS record + TLS certificate | edge | public | readers need a stable name; HTTPS terminates at the load balancer |
| CDN (optional) | edge | public | caches images and static pages, absorbs traffic spikes |
| Load balancer | presentation | public subnet | the single entry point; spreads readers across web servers |
| Web/app servers (render posts, admin UI) | application | **private subnet** | reachable only through the load balancer; never directly from the internet |
| Image/media storage (object store) | data | private bucket, served via CDN | uploads are not world-writable; only the app role can write |
| Database (posts, comments, users) | data | **isolated subnet** | no route to the internet; only the app tier can connect |
| Admin access | operations | none (SSM) | no open SSH port; sessions are authenticated and logged |

## Walk-through of a request

1. Reader opens the blog: DNS -> CDN -> load balancer (public subnet).
2. The load balancer picks a healthy app instance in a private subnet and forwards the request.
3. The app reads posts from the database in the isolated subnet over port 5432, which is allowed only from the app security group.
4. The response travels back the same way. The reader never learns the private addresses.

## Failure thinking

- One app instance dies: the load balancer health check drops it and the Auto Scaling Group replaces it.
- One availability zone is lost: the second AZ's subnets keep serving; Multi-AZ RDS fails over.
- A web server is compromised: it still cannot reach the internet-facing network paths of the database tier or other tiers beyond what its security group allows.

This repository's Terraform builds exactly this shape (minus CDN and object storage, which are small additions).
