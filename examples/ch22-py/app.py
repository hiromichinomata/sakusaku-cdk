#!/usr/bin/env python3
import aws_cdk as cdk

from ch22.other_stacks import ArchiveStack, ContainerStack, SiteStack, SolutionsSiteStack
from ch22.reports_stack import ReportsStack

app = cdk.App()
env = cdk.Environment(account="000000000000", region="us-east-1")

ReportsStack(app, "ReportsStack", env=env)
ArchiveStack(app, "ArchiveStack", env=env)
ContainerStack(app, "ContainerStack")
SiteStack(app, "SiteStack", env=env)
SolutionsSiteStack(app, "SolutionsSiteStack")

app.synth()
