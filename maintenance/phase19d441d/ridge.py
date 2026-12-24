"""Exact Ridge class from 19D.4.4.1C; imports/invariant helper only."""
import math
def req(c,m):
    if not c: raise ValueError(m)

class Ridge:
    """Expanding centered ridge via sufficient statistics; no refit on evaluation outcomes before maturity."""
    def __init__(self,nfeatures=4):
        self.k=nfeatures;self.n=0;self.sx=[0.]*self.k;self.sy=0.;self.xx=[[0.]*self.k for _ in range(self.k)];self.xy=[0.]*self.k
    def add(self,x,y):
        self.n+=1;self.sy+=y
        for i in range(self.k):
            self.sx[i]+=x[i];self.xy[i]+=x[i]*y
            for j in range(self.k):self.xx[i][j]+=x[i]*x[j]
    def predict(self,x,indices,penalty):
        n=self.n;m=self.sy/n;mu=[v/n for v in self.sx]
        mat=[[self.xx[i][j]/n-mu[i]*mu[j]+(penalty if i==j else 0.) for j in indices]+[self.xy[i]/n-mu[i]*m] for i in indices]
        k=len(indices)
        for j in range(k):
            pivot=max(range(j,k),key=lambda i:abs(mat[i][j]));mat[j],mat[pivot]=mat[pivot],mat[j]
            req(abs(mat[j][j])>1e-12,"ridge singular");den=mat[j][j]
            mat[j]=[v/den for v in mat[j]]
            for i in range(k):
                if i==j:continue
                f=mat[i][j];mat[i]=[a-f*b for a,b in zip(mat[i],mat[j])]
        return m+math.fsum(mat[j][-1]*(x[i]-mu[i]) for j,i in enumerate(indices))

