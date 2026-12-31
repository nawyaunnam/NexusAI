"""Read the original UCI workbook without changing it; cache derived aggregates."""
import io
import json
import zipfile
from collections import defaultdict
from datetime import datetime
from decimal import Decimal
from pathlib import Path
from openpyxl import load_workbook

DATA=Path(__file__).resolve().parent/'data'
URL='https://archive.ics.uci.edu/static/public/352/online%2Bretail.zip'

def summarize_workbook(path):
    workbook=load_workbook(path,read_only=True,data_only=True)
    try:
        rows=workbook.active.iter_rows(values_only=True)
        headers=next(rows)
        required=('InvoiceNo','StockCode','Description','Quantity','InvoiceDate','UnitPrice','CustomerID','Country')
        if tuple(headers[:8]) != required: raise ValueError('Unexpected UCI workbook columns')
        count=0
        excluded=0
        cancellations=0
        net=Decimal('0')
        gross=Decimal('0')
        monthly=defaultdict(lambda:Decimal('0'))
        countries=defaultdict(lambda:Decimal('0'))
        customers={}
        invoices=set()
        first=None
        last=None
        for row in rows:
            invoice,sku,description,qty,date,price,customer,country=row[:8]
            count+=1
            if not isinstance(date,datetime) or not isinstance(qty,(int,float)) or not isinstance(price,(int,float)):
                excluded+=1
                continue
            amount=Decimal(str(qty))*Decimal(str(price))
            first=min(first,date) if first else date
            last=max(last,date) if last else date
            net+=amount
            monthly[date.strftime('%Y-%m')]+=amount
            countries[str(country)]+=amount
            invoices.add(str(invoice))
            if str(invoice).upper().startswith('C') or qty<0: cancellations+=1
            if qty>0 and price>0 and not str(invoice).upper().startswith('C'):
                gross+=amount
                if customer is not None:
                    entry=customers.setdefault(str(customer),{'last':date,'orders':set(),'spend':Decimal('0')})
                    entry['last']=max(entry['last'],date)
                    entry['orders'].add(str(invoice))
                    entry['spend']+=amount
        if not first or not last: raise ValueError('No usable transactions in workbook')
        segments={'Recent repeat buyers':0,'Recent single-order buyers':0,'Inactive 90+ days':0}
        for c in customers.values():
            key='Inactive 90+ days' if (last-c['last']).days>=90 else 'Recent repeat buyers' if len(c['orders'])>=2 else 'Recent single-order buyers'
            segments[key]+=1
        return {'source_date':f'{first.date()} to {last.date()}','rows':count,'excluded_rows':excluded,'invoice_count':len(invoices),'net_sales_gbp':float(net.quantize(Decimal('.01'))),'positive_sales_gbp':float(gross.quantize(Decimal('.01'))),'cancellation_rows':cancellations,'customers':len(customers),'segments':segments,'segment_method':'Rule-based: recency relative to dataset end date and count of positive-value invoices. Not ML clustering.','monthly':[{'month':k,'sales':float(v.quantize(Decimal('.01')))} for k,v in sorted(monthly.items())],'countries':[{'country':k,'sales':float(v.quantize(Decimal('.01')))} for k,v in sorted(countries.items(),key=lambda item:item[1],reverse=True)[:6]],'currency':'GBP','attribution':'Chen, D. (2015). Online Retail. UCI Machine Learning Repository. DOI 10.24432/C5BW33. CC BY 4.0.'}
    finally:
        workbook.close()

def load_retail_summary(fetch):
    DATA.mkdir(exist_ok=True)
    summary=DATA/'retail-summary-v1.json'
    if summary.exists(): return json.loads(summary.read_text())
    book=DATA/'Online Retail.xlsx'
    if not book.exists():
        raw=fetch(URL)
        with zipfile.ZipFile(io.BytesIO(raw)) as archive:
            names=[n for n in archive.namelist() if n.endswith('.xlsx')]
            if len(names)!=1: raise ValueError('Unexpected UCI archive contents')
            if archive.getinfo(names[0]).file_size>64*1024*1024: raise ValueError('Workbook too large')
            book.write_bytes(archive.read(names[0]))
    result=summarize_workbook(book)
    temp=summary.with_suffix('.tmp')
    temp.write_text(json.dumps(result))
    temp.replace(summary)
    return result
