#!/bin/bash
# Run in AWS CloudShell (region: Mumbai ap-south-1) after uploading app.py, index.html, deploy.sh
set -e
R=ap-south-1; N=nagrik-awaaz; KEY=$(head -c 6 /dev/urandom | od -An -tx1 | tr -d ' \n')
ACC=$(aws sts get-caller-identity --query Account --output text)

aws dynamodb create-table --region $R --table-name $N --billing-mode PAY_PER_REQUEST \
  --attribute-definitions AttributeName=id,AttributeType=S --key-schema AttributeName=id,KeyType=HASH >/dev/null 2>&1 || echo "(table exists)"

aws iam create-role --role-name $N-role --assume-role-policy-document \
  '{"Version":"2012-10-17","Statement":[{"Effect":"Allow","Principal":{"Service":"lambda.amazonaws.com"},"Action":"sts:AssumeRole"}]}' >/dev/null 2>&1 || echo "(role exists)"
aws iam attach-role-policy --role-name $N-role --policy-arn arn:aws:iam::aws:policy/service-role/AWSLambdaBasicExecutionRole
aws iam put-role-policy --role-name $N-role --policy-name app --policy-document "{\"Version\":\"2012-10-17\",\"Statement\":[
 {\"Effect\":\"Allow\",\"Action\":[\"dynamodb:Scan\",\"dynamodb:PutItem\",\"dynamodb:UpdateItem\",\"dynamodb:GetItem\"],\"Resource\":\"arn:aws:dynamodb:$R:$ACC:table/$N\"},
 {\"Effect\":\"Allow\",\"Action\":[\"translate:TranslateText\",\"comprehend:DetectDominantLanguage\"],\"Resource\":\"*\"}]}"
sleep 12

rm -f f.zip && zip -q f.zip app.py index.html
ENV="Variables={TABLE=$N,ADMIN_KEY=$KEY}"
if aws lambda get-function --function-name $N --region $R >/dev/null 2>&1; then
  aws lambda update-function-code --function-name $N --zip-file fileb://f.zip --region $R >/dev/null
  aws lambda wait function-updated --function-name $N --region $R
  aws lambda update-function-configuration --function-name $N --environment "$ENV" --region $R >/dev/null
else
  aws lambda create-function --function-name $N --runtime python3.12 --handler app.handler --timeout 15 --memory-size 256 \
    --role arn:aws:iam::$ACC:role/$N-role --zip-file fileb://f.zip --environment "$ENV" --region $R >/dev/null
fi
aws lambda wait function-active --function-name $N --region $R

aws lambda create-function-url-config --function-name $N --auth-type NONE --region $R >/dev/null 2>&1 || true
aws lambda add-permission --function-name $N --statement-id url1 --action lambda:InvokeFunctionUrl --principal "*" --function-url-auth-type NONE --region $R >/dev/null 2>&1 || true
aws lambda add-permission --function-name $N --statement-id url2 --action lambda:InvokeFunction --principal "*" --invoked-via-function-url --region $R >/dev/null 2>&1 || true

URL=$(aws lambda get-function-url-config --function-name $N --region $R --query FunctionUrl --output text)
echo; echo "LIVE URL : $URL"; echo "ADMIN KEY: $KEY"
echo "Seed demo data : ${URL}api/seed?key=$KEY&lat=19.1334&lng=72.9133   (IIT Bombay area; change lat/lng for your city)"
echo "Admin view     : ${URL}?admin=$KEY"
