package be.ugent;

// IFC4X4 conversion extension for IFCtoRDF 0.4. See README and NOTICE.
import java.io.*;
import java.nio.*;
import java.nio.charset.*;
import java.nio.file.*;
import java.util.*;
import java.util.regex.*;
import java.net.URI;
import java.security.*;
import static java.nio.charset.StandardCharsets.UTF_8;

public final class Ifc44Writer {
    static final String X="https://w3id.org/express#", L="https://w3id.org/list#";
    static final Pattern SC=Pattern.compile("(?is)FILE_SCHEMA\\s*\\(\\s*\\(\\s*'([^']+)'\\s*\\)\\s*\\)");
    static final Pattern ROW=Pattern.compile("(?is)#(\\d+)\\s*=\\s*([a-z][a-z0-9_]*)\\s*(?=\\()");
    static final Pattern REAL=Pattern.compile("[+-]?(?:[0-9]+(?:\\.[0-9]*)?|\\.[0-9]+)(?:[Ee][+-]?[0-9]+)?");
    static final Pattern INT=Pattern.compile("[+-]?[0-9]+");
    static final class Def {
        final String name,kind; final String[] data;
        final List<String[]> props=new ArrayList<>();
        Def(String[] a){kind=a[0];name=a[1];data=Arrays.copyOfRange(a,2,a.length);}
    }
    final Map<String,Def> defs=new HashMap<>();
    String iri; final Map<Long,Def> ids=new HashMap<>();
    long cells=0, triples=0; BufferedWriter out;
    Ifc44Writer() throws IOException {
        try(BufferedReader r=new BufferedReader(new InputStreamReader(Objects.requireNonNull(getClass().getResourceAsStream("/ifc44.tsv")),UTF_8))){
            String line; while((line=r.readLine())!=null){
                String[] a=line.split("\t");
                if(a[0].equals("N"))iri=a[1];
                else if(a[0].equals("P"))defs.get(uc(a[1])).props.add(a);
                else defs.put(uc(a[1]),new Def(a));
            }
        }
    }
    static String ontology() throws IOException {return new Ifc44Writer().iri;}
    static String uc(String s){return s.toUpperCase(Locale.ROOT);}
    static IOException bad(String s){return new IOException(s);}
    static class Records implements Closeable {
        final PushbackReader r;
        Records(Path f)throws IOException {r=new PushbackReader(Files.newBufferedReader(f,UTF_8),2);}
        String next()throws IOException{
            StringBuilder b=new StringBuilder(); int q=0,i;
            while((i=r.read())!=-1){
                if(q!=0){b.append((char)i);if(i==q){int j=r.read();if(q==39&&j==39)b.append((char)j);else{q=0;if(j>=0)r.unread(j);}}}
                else if(i==39||i==34){q=i;b.append((char)i);}
                else if(i=='/'){int j=r.read();if(j=='*'){int prev=0;while((j=r.read())>=0&&!(prev=='*'&&j=='/'))prev=j;if(j<0)throw bad("Unclosed STEP comment");b.append(' ');}else{b.append('/');if(j>=0)r.unread(j);}}
                else if(i==';')return b.toString().trim();
                else if(i!=0xfeff)b.append((char)i);
            }
            if(q!=0 || !b.toString().trim().isEmpty())throw bad("Incomplete STEP record");return null;
        }
        public void close()throws IOException{r.close();}
    }
    static String header(Path f)throws IOException{
        try(Records r=new Records(f)){String s;while((s=r.next())!=null){
            if(uc(s).startsWith("FILE_SCHEMA")){Matcher m=SC.matcher(s);if(!m.matches())throw bad("Unsupported FILE_SCHEMA: "+s);return uc(m.group(1));}
            if(s.equalsIgnoreCase("DATA"))break;
        }}throw bad("Missing FILE_SCHEMA");
    }
    static String digest(Path f)throws IOException {
        try(InputStream in=Files.newInputStream(f)){MessageDigest d=MessageDigest.getInstance("SHA-256");byte[] b=new byte[65536];int n;while((n=in.read(b))>=0)d.update(b,0,n);StringBuilder s=new StringBuilder();for(byte v:d.digest())s.append(String.format("%02x",v));return s.toString();}
        catch(NoSuchAlgorithmException e){throw new AssertionError(e);}
    }
    static void convert(Path src, Path dst,String base)throws IOException{
        if(!"IFC4X4".equals(header(src)))throw bad("Input does not declare IFC4X4");
        if(!URI.create(base).isAbsolute()||base.matches(".*[<>\\s].*")||!(base.endsWith("/")||base.endsWith("#")||base.endsWith(":")))throw bad("Use an absolute instance base URI ending in /, # or :");
        if(Files.exists(dst)&&Files.isSameFile(src,dst))throw bad("Output equals input");
        Ifc44Writer w=new Ifc44Writer();w.visit(src,false);
        Path tmp=Files.createTempFile(dst.toAbsolutePath().getParent(),".ifc44-",".tmp");
        try{
            try(BufferedWriter b=Files.newBufferedWriter(tmp,UTF_8)){
                w.out=b;
                b.write("@prefix ifc: <"+w.iri+"#> .\n@prefix inst: <"+base+"> .\n@prefix express: <"+X+"> .\n@prefix list: <"+L+"> .\n@prefix owl: <http://www.w3.org/2002/07/owl#> .\n@prefix xsd: <http://www.w3.org/2001/XMLSchema#> .\n");
                w.emit("inst:","a","owl:Ontology");w.emit("inst:","owl:imports","<"+w.iri+">");
                w.visit(src,true);
            }
            try{Files.move(tmp,dst,StandardCopyOption.ATOMIC_MOVE,StandardCopyOption.REPLACE_EXISTING);}
            catch(AtomicMoveNotSupportedException e){Files.move(tmp,dst,StandardCopyOption.REPLACE_EXISTING);}
            System.out.println("IFC4X4: "+w.ids.size()+" STEP instances, "+w.triples+" triples -> "+dst);
        }finally{Files.deleteIfExists(tmp);}
    }
    void visit(Path src,boolean write)throws IOException{
        boolean data=false,seen=false,end=false,done=false;int count=0;
        try(Records r=new Records(src)){String s;while((s=r.next())!=null){
            if(s.equalsIgnoreCase("DATA")){if(seen)throw bad("Multiple DATA sections not supported");seen=data=true;continue;}
            if(!data){if(s.equalsIgnoreCase("END-ISO-10303-21"))done=true;continue;}
            if(s.equalsIgnoreCase("ENDSEC")){end=true;data=false;continue;}
            Matcher m=ROW.matcher(s);if(!m.lookingAt())throw bad("Unsupported STEP record: "+s.substring(0,Math.min(80,s.length())));
            long id=Long.parseLong(m.group(1));Def d=defs.get(uc(m.group(2)));
            if(d==null||!d.kind.equals("E"))throw bad("#"+id+": unsupported entity "+m.group(2));
            if(!write){if(ids.put(id,d)!=null)throw bad("Duplicate STEP #"+id);continue;}
            try {
                if(ids.get(id)!=d)throw bad("Input changed between passes");
                Cursor c=new Cursor(s,m.end());List<Object> vals=c.list();c.ws();if(c.pos!=s.length()||vals.size()!=d.props.size())throw bad("Expected "+d.props.size()+" attributes, found "+vals.size());
                String sub=inst(id,d);emit(sub,"a","ifc:"+d.name);
                for(int i=0;i<vals.size();i++){
                    Object v=vals.get(i);if("$".equals(v)||"*".equals(v))continue;
                    String[] p=d.props.get(i);
                    try{attribute(sub,"ifc:"+p[2],p[3],v,p[4]);}catch(Exception e){throw bad(p[2]+": "+e.getMessage());}
                }
                count++;
            }catch(Exception e){throw bad("#"+id+" "+d.name+": "+e.getMessage());}
        }}
        if(!seen||!end||!done||ids.isEmpty()||(write&&count!=ids.size()))throw bad("Incomplete IFC DATA section / no instances");
    }
    void emit(String s,String p,String o)throws IOException{out.write(s);out.write(' ');out.write(p);out.write(' ');out.write(o);out.write(" .\n");triples++;}
    String blank(){return "_:v"+(++cells);}
    String inst(long id,Def d){return "inst:"+d.name+"_"+id;}
    static class Typed{String name;Object val;Typed(String n,Object v){name=uc(n);val=v;}}
    static class Cursor{
        String s;int pos;
        Cursor(String s,int p){this.s=s;pos=p;}
        void ws(){while(pos<s.length()&&Character.isWhitespace(s.charAt(pos)))pos++;}
        List<Object> list()throws IOException{
            ws();if(s.charAt(pos++)!='(')throw bad("Expected (");ArrayList<Object> a=new ArrayList<>();ws();
            if(s.charAt(pos)==')'){pos++;return a;}
            while(true){a.add(value());ws();char c=s.charAt(pos++);if(c==')')return a;if(c!=',')throw bad("Expected comma at "+pos);}
        }
        Object value()throws IOException{
            ws();int start=pos;char c=s.charAt(pos);
            if(c=='(')return list();
            if(c==39||c==34){
                pos++;while(pos<s.length()){if(s.charAt(pos++)==c){if(c==39&&pos<s.length()&&s.charAt(pos)==39){pos++;continue;}return s.substring(start,pos);}}
                throw bad("Unclosed quoted value");
            }
            while(pos<s.length()&&",()".indexOf(s.charAt(pos))<0&&!Character.isWhitespace(s.charAt(pos)))pos++;
            String token=s.substring(start,pos);
            if(token.isEmpty())throw bad("Missing value");ws();
            if(pos<s.length()&&s.charAt(pos)=='('){List<Object> a=list();if(a.size()!=1)throw bad("Typed value arity");return new Typed(token,a.get(0));}
            return token;
        }
    }
    String q(String uri)throws IOException{
        if(uri.startsWith(iri+"#"))return "ifc:"+uri.substring(iri.length()+1);
        if(uri.startsWith(X))return "express:"+uri.substring(X.length());
        throw bad("Unknown class namespace "+uri);
    }
    String term(String name){return (defs.containsKey(uc(name))?"ifc:":"express:")+name;}
    String listClass(String spec){return term(spec.substring(spec.lastIndexOf('|')+1))+repeatList(spec);}
    String repeatList(String spec){StringBuilder b=new StringBuilder();for(char c:spec.toCharArray())if(c=='|')b.append("_List");return b.toString();}
    boolean compatible(String expected,String actual){
        if(expected.equals(actual))return true;
        Def e=defs.get(uc(expected)),a=defs.get(uc(actual));if(e==null||a==null)return false;
        if(e.kind.equals("S")){for(String opt:e.data)if(compatible(opt,actual))return true;return false;}
        return a.kind.equals("E")&&!a.data[0].equals("-")&&compatible(expected,a.data[0]);
    }
    void attribute(String s,String p,String spec,Object v,String range)throws IOException{
        if(spec.startsWith("SET|")||spec.startsWith("BAG|")){
            if(!(v instanceof List))throw bad("Expected aggregate");List<?> a=(List<?>)v;
            if(a.isEmpty())throw bad("Empty SET/BAG cannot be distinguished from an absent property in this mapping");
            Set<String> seen=new HashSet<>();for(Object item:a){String t=val(spec.substring(4),item,null);if(!seen.add(t))throw bad("Duplicate SET/BAG term cannot be represented losslessly");emit(s,p,t);}return;
        }
        emit(s,p,val(spec,v,q(range)));
    }
    String val(String spec,Object v,String forced)throws IOException{
        if(v instanceof Typed){Typed t=(Typed)v;Def typ=defs.get(t.name);
            if(typ==null||!compatible(spec,typ.name))throw bad("Unexpected typed value "+t.name+" for "+spec);
            return val(typ.name,t.val,"ifc:"+typ.name);}
        if(v instanceof String&&((String)v).startsWith("#")){
            long id=Long.parseLong(((String)v).substring(1));Def d=ids.get(id);
            if(d==null||!compatible(spec,d.name))throw bad("Missing or incompatible reference "+v+" for "+spec);
            return inst(id,d);
        }
        String ty=forced==null?(spec.contains("|")?listClass(spec):term(spec)):forced;
        Def d=defs.get(uc(spec));
        if(d!=null){
            if(d.kind.equals("V")){String s=String.valueOf(v);if(s.length()<3||s.charAt(0)!='.'||!s.endsWith("."))throw bad("Expected enumeration");s=uc(s.substring(1,s.length()-1));if(!Arrays.asList(d.data).contains(s))throw bad("Unknown enum "+s);return "ifc:"+s;}
            if(d.kind.equals("T"))return val(d.data[0],v,ty);
            throw bad("Expected reference or typed SELECT value for "+spec);
        }
        if(spec.contains("|")){
            if(!(v instanceof List))throw bad("Expected ordered aggregate");String item=spec.substring(spec.indexOf('|')+1);
            if(!(spec.startsWith("LIST|")||spec.startsWith("ARRAY|")))throw bad("Unsupported nested aggregate "+spec);
            List<?> a=(List<?>)v;String head=blank(),here=head;emit(here,"a",ty);
            if(a.isEmpty())emit(here,"a","list:EmptyList");
            for(int i=0;i<a.size();i++){
                if(i>0){String next=blank();emit(here,"list:hasNext",next);here=next;emit(here,"a",listClass(spec));}
                emit(here,"list:hasContents",val(item,a.get(i),null));}
            return head;
        }
        if(!(v instanceof String))throw bad("Expected primitive "+spec);
        String t=(String)v,p,lex;
        switch(spec){
            case "STRING": if(!t.startsWith("'")||!t.endsWith("'"))throw bad("Expected string");p="hasString";lex=lit(decode(t.substring(1,t.length()-1)));break;
            case "REAL":case "NUMBER": if(!REAL.matcher(t).matches())throw bad("Invalid number "+t);p="hasDouble";lex=lit(t)+"^^xsd:double";break;
            case "INTEGER":if(!INT.matcher(t).matches())throw bad("Invalid integer "+t);p="hasInteger";lex=lit(t)+"^^xsd:integer";break;
            case "BOOLEAN":if(!t.equals(".T.")&&!t.equals(".F."))throw bad("Invalid boolean");p="hasBoolean";lex=t.equals(".T.")?"true":"false";break;
            case "LOGICAL":if(!Arrays.asList(".T.",".F.",".U.").contains(t))throw bad("Invalid logical");p="hasLogical";lex="express:"+(t.equals(".T.")?"TRUE":t.equals(".F.")?"FALSE":"UNKNOWN");break;
            case "BINARY":if(!t.matches("\"0([0-9A-Fa-f]{2})*\""))throw bad("Non-octet or invalid STEP binary; conversion stopped");p="hasHexBinary";lex=lit(t.substring(2,t.length()-1))+"^^xsd:hexBinary";break;
            default: throw bad("Unsupported primitive "+spec);
        }
        String b=blank();emit(b,"a",ty);emit(b,"express:"+p,lex);return b;
    }
    static String lit(String s){
        StringBuilder b=new StringBuilder("\"");for(int i=0;i<s.length();i++){char c=s.charAt(i);
            if(c=='"'||c=='\\')b.append('\\').append(c);else if(c<32||c==127)b.append(String.format("\\u%04X",(int)c));else b.append(c);}
        return b.append('"').toString();
    }
    static String decode(String s)throws IOException{
        s=s.replace("''","'");if(s.indexOf('\\')<0)return s;StringBuilder b=new StringBuilder();int page=1;
        for(int i=0;i<s.length();){
            char c=s.charAt(i++);if(c!='\\'){b.append(c);continue;}
            if(s.startsWith("\\",i)){b.append('\\');i++;continue;}
            if(s.startsWith("X2\\",i)||s.startsWith("X4\\",i)){
                boolean two=s.charAt(i+1)=='2';int start=i+3,end=s.indexOf("\\X0\\",start);
                if(end<0||(end-start)%(two?4:8)!=0)throw bad("Malformed Unicode escape");byte[] bytes=new byte[(end-start)/2];
                for(int j=0;j<bytes.length;j++)bytes[j]=(byte)Integer.parseInt(s.substring(start+2*j,start+2*j+2),16);
                b.append(Charset.forName(two?"UTF-16BE":"UTF-32BE").newDecoder().decode(ByteBuffer.wrap(bytes)));i=end+4;continue;
            }
            if(s.startsWith("X\\",i)){b.append((char)Integer.parseInt(s.substring(i+2,i+4),16));i+=4;continue;}
            if(s.startsWith("S\\",i)){byte[] bs={(byte)(s.charAt(i+2)+128)};b.append(new String(bs,Charset.forName("ISO-8859-"+page)));i+=3;continue;}
            if(s.charAt(i)=='P'&&i+2<s.length()&&s.charAt(i+1)>='A'&&s.charAt(i+1)<='I'&&s.charAt(i+2)=='\\'){page=s.charAt(i+1)-'A'+1;i+=3;continue;}
            throw bad("Unsupported STEP escape at "+i);
        }return b.toString();
    }
}
